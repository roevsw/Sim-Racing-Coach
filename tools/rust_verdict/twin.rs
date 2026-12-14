// The same three kernels as twin.c, in Rust, as a `cdylib` with a C ABI — which is what a Rust
// helper inside Sim Coach would be: a compiled object called from Python, in one call per lap (or
// per column), exactly like the C twin, so the two are measured by the same harness in the same way.
//
// Build:  rustc --crate-type cdylib -C opt-level=3 -o libtwin_rs.so twin.rs
//
// No crate is used: `std` only. That matters for the verdict, because a PyO3 module would need
// crates.io, a maturin build and a wheel per Python version and platform; this needs neither.

use std::str;

#[inline]
fn blank(bytes: &[u8]) -> bool {
    bytes.iter().all(|b| *b == b' ' || *b == b'\t' || *b == b'\r')
}

#[inline]
fn number(bytes: &[u8]) -> Option<f64> {
    // The same conversion `float(text)` makes: UTF-8, correctly rounded, None when it is not a number.
    str::from_utf8(bytes).ok()?.trim().parse::<f64>().ok()
}

/// One column of CSV text (values separated by '\n') -> values + an "is empty" mask.
#[no_mangle]
pub unsafe extern "C" fn col_parse(
    text: *const u8,
    len: usize,
    integer_kind: i32,
    out: *mut f64,
    none: *mut u8,
) -> i64 {
    let bytes = std::slice::from_raw_parts(text, len);
    let mut row: usize = 0;
    let mut at: usize = 0;
    while at < len {
        let end = match bytes[at..].iter().position(|b| *b == b'\n') {
            Some(offset) => at + offset,
            None => len,
        };
        let cell = &bytes[at..end];
        // a blank cell is an empty value, exactly as `parse_value` reads "" — it is still a row
        let value = if cell.is_empty() || blank(cell) { None } else { number(cell) };
        match value {
            Some(value) => {
                *out.add(row) = if integer_kind != 0 { value.trunc() } else { value };
                *none.add(row) = 0;
            }
            None => {
                *out.add(row) = 0.0;
                *none.add(row) = 1;
            }
        }
        row += 1;
        if end == len {
            break;
        }
        at = end + 1;
    }
    row as i64
}

/// A whole CSV text -> the wanted columns as arrays. `idx` must be non-decreasing.
#[no_mangle]
pub unsafe extern "C" fn csv_columns(
    text: *const u8,
    len: usize,
    ncols: usize,
    idx: *const i32,
    integers: *const i32,
    out: *const *mut f64,
    none: *const *mut u8,
    capacity: usize,
    lines_seen: *mut i64,
) -> i64 {
    let bytes = std::slice::from_raw_parts(text, len);
    let wanted = std::slice::from_raw_parts(idx, ncols);
    let kinds = std::slice::from_raw_parts(integers, ncols);
    let outs = std::slice::from_raw_parts(out, ncols);
    let nones = std::slice::from_raw_parts(none, ncols);
    let mut row: usize = 0;
    let mut seen: i64 = 0;
    for line in bytes.split(|b| *b == b'\n') {
        if row >= capacity {
            break;
        }
        if line.is_empty() {
            continue;
        }
        seen += 1;
        if seen == 1 {
            continue; // the header
        }
        let mut col: i32 = 0;
        let mut k: usize = 0;
        for cell in line.split(|b| *b == b',') {
            while k < ncols && wanted[k] < col {
                *nones[k].add(row) = 1;
                *outs[k].add(row) = 0.0;
                k += 1;
            }
            if k < ncols && wanted[k] == col {
                match number(cell) {
                    Some(value) => {
                        *outs[k].add(row) = if kinds[k] != 0 { value.trunc() } else { value };
                        *nones[k].add(row) = 0;
                    }
                    None => {
                        *outs[k].add(row) = 0.0;
                        *nones[k].add(row) = 1;
                    }
                }
                k += 1;
            }
            col += 1;
        }
        while k < ncols {
            *nones[k].add(row) = 1;
            *outs[k].add(row) = 0.0;
            k += 1;
        }
        row += 1;
    }
    *lines_seen = seen;
    row as i64
}

#[inline]
fn take_int(bytes: &[u8], at: &mut usize) -> Option<i64> {
    let start = *at;
    let mut index = start;
    if index < bytes.len() && (bytes[index] == b'-' || bytes[index] == b'+') {
        index += 1;
    }
    let digits = index;
    while index < bytes.len() && bytes[index].is_ascii_digit() {
        index += 1;
    }
    if index == digits {
        return None;
    }
    *at = index;
    str::from_utf8(&bytes[start..index]).ok()?.parse::<i64>().ok()
}

#[inline]
fn take_float(bytes: &[u8], at: &mut usize) -> Option<f64> {
    let start = *at;
    let mut index = start;
    while index < bytes.len()
        && (bytes[index].is_ascii_digit()
            || bytes[index] == b'-'
            || bytes[index] == b'+'
            || bytes[index] == b'.'
            || bytes[index] == b'e'
            || bytes[index] == b'E')
    {
        index += 1;
    }
    if index == start {
        return None;
    }
    *at = index;
    str::from_utf8(&bytes[start..index]).ok()?.parse::<f64>().ok()
}

#[inline]
fn skip(bytes: &[u8], at: &mut usize, byte: u8) {
    if *at < bytes.len() && bytes[*at] == byte {
        *at += 1;
    }
}

/// `laps.facts.decode_line`: "n|d0|x0|z0|dx,dz,..." -> n*3 doubles.
#[no_mangle]
pub unsafe extern "C" fn decode_line(
    text: *const u8,
    len: usize,
    out: *mut f64,
    capacity: usize,
) -> i64 {
    let bytes = std::slice::from_raw_parts(text, len);
    let mut at = 0usize;
    let count = match take_int(bytes, &mut at) {
        Some(value) if value > 0 => value,
        _ => return 0,
    };
    skip(bytes, &mut at, b'|');
    let d0 = match take_float(bytes, &mut at) {
        Some(value) => value / 100.0,       // stored in centimetres
        None => return 0,
    };
    skip(bytes, &mut at, b'|');
    let mut x = match take_int(bytes, &mut at) {
        Some(value) => value,
        None => return 0,
    };
    skip(bytes, &mut at, b'|');
    let mut z = match take_int(bytes, &mut at) {
        Some(value) => value,
        None => return 0,
    };
    skip(bytes, &mut at, b'|');
    let mut distance = d0;
    let mut made: usize = 1;
    *out = d0;
    *out.add(1) = x as f64 / 100.0;
    *out.add(2) = z as f64 / 100.0;
    while at < bytes.len() && (made as i64) < count && made < capacity {
        let dx = match take_int(bytes, &mut at) {
            Some(value) => value,
            None => break,
        };
        skip(bytes, &mut at, b',');
        let dz = match take_int(bytes, &mut at) {
            Some(value) => value,
            None => break,
        };
        skip(bytes, &mut at, b',');
        distance += 2.0;
        x += dx;
        z += dz;
        *out.add(3 * made) = distance;
        *out.add(3 * made + 1) = x as f64 / 100.0;
        *out.add(3 * made + 2) = z as f64 / 100.0;
        made += 1;
    }
    made as i64
}
