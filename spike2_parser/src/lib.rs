//! spike2_parser: fast reader for Spike2 text exports (.txt).
//!
//! This is a line-for-line port of `twitch_torque.io._parse_file_python`,
//! which is the reference. Both must return the same result for every file;
//! tests/test_txt_parser.py checks this on generated variants and on real
//! exports. Change the two together.
//!
//! Numbers are converted with Rust's standard `str::parse::<f64>`, which is
//! correctly rounded, so every sample equals Python's `float()` of the same
//! text, bit for bit.
//!
//! Returns (channels: dict[str, ndarray], marker_sources: list[str] sorted,
//!          fs: int, stim: dict[source, dict[code, list[float]]]).

use numpy::IntoPyArray;
use pyo3::exceptions::{PyIOError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

/// Python's `str.isspace()` for a Latin-1 character.
#[inline]
fn is_space(b: u8) -> bool {
    matches!(b, 9..=13 | 28..=32 | 0x85 | 0xA0)
}

fn strip(s: &[u8]) -> &[u8] {
    let a = s.iter().position(|&b| !is_space(b)).unwrap_or(s.len());
    let z = s.iter().rposition(|&b| !is_space(b)).map_or(a, |i| i + 1);
    &s[a..z]
}

/// `_clean`: strip, drop one pair of surrounding quotes, strip again.
fn clean(s: &[u8]) -> &[u8] {
    let s = strip(s);
    if s.len() >= 2 && s[0] == b'"' && s[s.len() - 1] == b'"' {
        strip(&s[1..s.len() - 1])
    } else {
        s
    }
}

fn first_field(line: &[u8]) -> &[u8] {
    clean(line.split(|&b| b == b'\t').next().unwrap_or(&[]))
}

fn tab_fields(line: &[u8]) -> Vec<&[u8]> {
    line.split(|&b| b == b'\t').map(clean).collect()
}

fn latin1(s: &[u8]) -> String {
    s.iter().map(|&b| b as char).collect()
}

/// Python `float()` of an already-stripped field.
fn py_float(s: &[u8]) -> Option<f64> {
    std::str::from_utf8(s).ok()?.parse::<f64>().ok()
}

/// Python's `int(float(x))`: truncation toward zero, finite values only.
fn py_int(v: f64) -> Option<i64> {
    if v.is_finite() { Some(v.trunc() as i64) } else { None }
}

/// The marker-row pattern `^\s*([\d.]+)\s+"?(.)\?\?\?"?`, applied to the
/// stripped line. Returns (time text, code character).
fn match_marker(line: &[u8]) -> Option<(&[u8], u8)> {
    let mut i = 0;
    while i < line.len() && (line[i].is_ascii_digit() || line[i] == b'.') {
        i += 1;
    }
    if i == 0 {
        return None;
    }
    let t = &line[..i];
    let ws = i;
    while i < line.len() && is_space(line[i]) {
        i += 1;
    }
    // `\s+"?(.)\?\?\?`: like the regex, try the longest run of whitespace
    // first, then shorter ones, each with and then without the quote.
    for end in (ws + 1..=i).rev() {
        for skip in [1usize, 0] {
            if skip == 1 && line.get(end) != Some(&b'"') {
                continue;
            }
            let c = end + skip;
            if c + 4 <= line.len() && &line[c + 1..c + 4] == b"???" {
                return Some((t, line[c]));
            }
        }
    }
    None
}

struct Block {
    name: String,
    codes: Vec<(String, Vec<f64>)>,
}

#[pyfunction]
fn parse_file(py: Python<'_>, path: &str) -> PyResult<Py<PyAny>> {
    let raw = std::fs::read(path)
        .map_err(|e| PyIOError::new_err(format!("Cannot read {path}: {e}")))?;

    // "\r\n" and lone "\r" both end a line, as in the Python reader.
    let mut text = Vec::with_capacity(raw.len());
    let mut k = 0;
    while k < raw.len() {
        if raw[k] == b'\r' {
            text.push(b'\n');
            if raw.get(k + 1) == Some(&b'\n') {
                k += 1;
            }
        } else {
            text.push(raw[k]);
        }
        k += 1;
    }
    let lines: Vec<&[u8]> = text.split(|&b| b == b'\n').collect();
    let n = lines.len();

    // ── Sample rate from the SUMMARY block ──────────────────────────────────
    let mut fs: i64 = 0;
    let mut in_summary = false;
    for line in &lines {
        let t = clean(line);
        if t.eq_ignore_ascii_case(b"SUMMARY") {
            in_summary = true;
            continue;
        }
        if in_summary {
            if t.is_empty() {
                continue;
            }
            let f = first_field(line);
            if f.eq_ignore_ascii_case(b"CHANNEL") || f.eq_ignore_ascii_case(b"INFORMATION") {
                break;
            }
            let fields = tab_fields(line);
            if fields.len() >= 4 && fields[1].eq_ignore_ascii_case(b"waveform") {
                if let Some(v) = py_float(fields[3]).and_then(py_int) {
                    fs = v;
                    break;
                }
            }
        }
    }

    // ── CHANNEL blocks ──────────────────────────────────────────────────────
    let channels = PyDict::new(py);
    let mut marker_sources: Vec<String> = Vec::new();
    let mut stim: Vec<Block> = Vec::new();

    let mut i = 0;
    while i < n {
        if !first_field(lines[i]).eq_ignore_ascii_case(b"CHANNEL") {
            i += 1;
            continue;
        }
        let mut j = i + 1;
        while j < n && clean(lines[j]).is_empty() {
            j += 1;
        }
        if j >= n {
            break;
        }
        let block_type = clean(lines[j]);
        let mut k = j + 1;
        while k < n && clean(lines[k]).is_empty() {
            k += 1;
        }
        if k >= n {
            break;
        }
        let block_name = latin1(clean(lines[k]));
        let block_end = (k + 1..n)
            .find(|&m| first_field(lines[m]).eq_ignore_ascii_case(b"CHANNEL"))
            .unwrap_or(n);
        let data = &lines[k + 1..block_end];

        let is_wave = block_type.eq_ignore_ascii_case(b"waveform");
        let is_marker = block_type.eq_ignore_ascii_case(b"marker")
            || block_type.eq_ignore_ascii_case(b"evt+")
            || block_type.eq_ignore_ascii_case(b"event");

        if is_wave {
            let mut start = None;
            let mut fs_local = fs;
            for (li, dl) in data.iter().enumerate() {
                if first_field(dl).eq_ignore_ascii_case(b"START") {
                    start = Some(li + 1);
                    let sf = tab_fields(dl);
                    if sf.len() >= 3 && fs_local == 0 {
                        if let Some(iv) = py_float(sf[2]) {
                            if iv > 0.0 {
                                // Python's round() rounds halves to even.
                                if let Some(v) = py_int((1.0 / iv).round_ties_even()) {
                                    fs_local = v;
                                }
                            }
                        }
                    }
                    break;
                }
                if fs_local == 0 {
                    let sf = tab_fields(dl);
                    if sf.len() >= 2 {
                        if let Some(f) = py_float(sf[1]) {
                            if f > 100.0 {
                                if let Some(v) = py_int(f) {
                                    fs_local = v;
                                }
                            }
                        }
                    }
                }
            }
            if fs == 0 && fs_local > 0 {
                fs = fs_local;
            }
            if let Some(s) = start {
                let mut samples = Vec::with_capacity(data.len() - s);
                for (li, dl) in data[s..].iter().enumerate() {
                    for tok in dl.split(|&b| is_space(b)).filter(|t| !t.is_empty()) {
                        match py_float(tok) {
                            Some(v) => samples.push(v),
                            None => {
                                return Err(PyValueError::new_err(format!(
                                    "Channel '{}', line {}: '{}' is not a number.",
                                    block_name,
                                    k + 2 + s + li,
                                    latin1(tok)
                                )))
                            }
                        }
                    }
                }
                if !samples.is_empty() {
                    channels.set_item(&block_name, samples.into_pyarray(py))?;
                }
            }
        } else if is_marker {
            if !marker_sources.contains(&block_name) {
                marker_sources.push(block_name.clone());
            }
            let mut codes: Vec<(String, Vec<f64>)> = Vec::new();
            for dl in data {
                if let Some((t, c)) = match_marker(strip(dl)) {
                    let v = py_float(t).ok_or_else(|| {
                        PyValueError::new_err(format!(
                            "could not convert string to float: '{}'",
                            latin1(t)
                        ))
                    })?;
                    let code = (c as char).to_string();
                    match codes.iter_mut().find(|(k, _)| *k == code) {
                        Some((_, v_list)) => v_list.push(v),
                        None => codes.push((code, vec![v])),
                    }
                }
            }
            // A later block of the same name replaces the earlier one.
            match stim.iter_mut().find(|b| b.name == block_name) {
                Some(b) => b.codes = codes,
                None => stim.push(Block { name: block_name.clone(), codes }),
            }
        }
        i = block_end;
    }

    if channels.is_empty() {
        return Err(PyValueError::new_err(
            "No Waveform channel data found — check Spike2 export format.",
        ));
    }

    marker_sources.sort();
    let py_stim = PyDict::new(py);
    for b in &stim {
        let d = PyDict::new(py);
        for (code, times) in &b.codes {
            d.set_item(code, PyList::new(py, times)?)?;
        }
        py_stim.set_item(&b.name, d)?;
    }
    let out = (channels, PyList::new(py, &marker_sources)?, fs, py_stim);
    Ok(out.into_pyobject(py)?.into_any().unbind())
}

#[pymodule]
fn spike2_parser(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(parse_file, m)?)?;
    Ok(())
}
