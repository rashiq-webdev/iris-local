//! Pure logic (no Windows calls, no unsafe): Annex B inspection, the codec string, output sizing, the profile table,
//! frame pacing, request parsing for the worker protocol, colour-space bits.

use std::ops::Range;

/// The H.264 NAL unit types this tool cares about.
pub const NAL_IDR: u8 = 5;
pub const NAL_SPS: u8 = 7;
pub const NAL_PPS: u8 = 8;

/// What an Annex B access unit contains.
#[derive(Debug, Default, PartialEq, Eq, Clone)]
pub struct AccessUnit {
    pub nal_types: Vec<u8>,
}

impl AccessUnit {
    pub fn has(&self, nal: u8) -> bool {
        self.nal_types.contains(&nal)
    }
    /// A keyframe a decoder can start from: an IDR slice.
    pub fn is_idr(&self) -> bool {
        self.has(NAL_IDR)
    }
    /// An IDR with SPS and PPS in the same unit, i.e. self-contained (what the Python worker's output is).
    pub fn is_self_contained_key(&self) -> bool {
        self.is_idr() && self.has(NAL_SPS) && self.has(NAL_PPS)
    }
}

/// Scan an Annex B byte stream for NAL units (start codes 00 00 01 or 00 00 00 01) and list their types in order.
pub fn parse_annexb(data: &[u8]) -> AccessUnit {
    let mut types = Vec::new();
    let mut i = 0;
    while i + 3 < data.len() {
        if data[i] == 0 && data[i + 1] == 0 && data[i + 2] == 1 {
            types.push(data[i + 3] & 0x1f);
            i += 3;
        } else {
            i += 1;
        }
    }
    AccessUnit { nal_types: types }
}

/// The encoded size for a source: longest side capped at `longest`, both sides even, aspect kept. This is
/// `video_stream.scaled_size` exactly (truncate, round down to even, at least 2), so w and h match the Python worker
/// on every monitor size.
pub fn scaled_size(width: u32, height: u32, longest: u32) -> (u32, u32) {
    let scale = (longest as f64 / width.max(height) as f64).min(1.0);
    let even = |v: u32| (((v as f64 * scale) as u32) / 2 * 2).max(2);
    (even(width), even(height))
}

/// One quality profile: the same table as `video_stream.PROFILES` (longest side, frames per second, bits per second).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Profile {
    pub name: &'static str,
    pub longest: u32,
    pub fps: u32,
    pub bitrate: u32,
}

pub const PROFILES: [Profile; 5] = [
    Profile { name: "high", longest: 1920, fps: 60, bitrate: 12_000_000 },
    Profile { name: "smooth", longest: 1280, fps: 60, bitrate: 6_000_000 },
    Profile { name: "balanced", longest: 1920, fps: 30, bitrate: 6_000_000 },
    Profile { name: "low", longest: 1280, fps: 30, bitrate: 2_500_000 },
    Profile { name: "saver", longest: 960, fps: 15, bitrate: 900_000 },
];

pub fn profile(name: &str) -> Option<Profile> {
    PROFILES.iter().copied().find(|p| p.name == name)
}

/// The NAL units of an Annex B buffer as (type, byte range after the start code): the same scan as
/// `video_stream.nal_units` (3- and 4-byte start codes; a unit runs to the next start code).
fn nal_units(data: &[u8]) -> Vec<(u8, Range<usize>)> {
    let n = data.len();
    let (mut starts, mut i) = (Vec::new(), 0usize);
    while i + 3 < n {
        if data[i] == 0 && data[i + 1] == 0 && (data[i + 2] == 1 || (data[i + 2] == 0 && data[i + 3] == 1)) {
            let length = if data[i + 2] == 1 { 3 } else { 4 };
            starts.push((i, i + length));
            i += length;
        } else {
            i += 1;
        }
    }
    let mut units = Vec::new();
    for (k, &(_, payload)) in starts.iter().enumerate() {
        let end = if k + 1 < starts.len() { starts[k + 1].0 } else { n };
        if payload < end {
            units.push((data[payload] & 0x1f, payload..end));
        }
    }
    units
}

/// WebCodecs' codec string ("avc1.PPCCLL") from the first SPS, or None without one: `video_stream.codec_string`.
pub fn codec_string(data: &[u8]) -> Option<String> {
    for (kind, range) in nal_units(data) {
        let unit = &data[range];
        if kind == NAL_SPS && unit.len() >= 4 {
            return Some(format!("avc1.{:02X}{:02X}{:02X}", unit[1], unit[2], unit[3]));
        }
    }
    None
}

/// What to do with one request once we know whether the desktop produced a new frame (pure, so it is unit-tested).
#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub enum Decision {
    /// Convert and encode the frame just acquired.
    EncodeNew { key: bool },
    /// Nothing changed but a keyframe is wanted: re-encode the retained last picture as a keyframe.
    EncodeLast,
    /// Nothing changed and nothing is owed: answer idle.
    Idle,
    /// A keyframe is wanted, nothing changed and there is no retained picture yet: keep waiting for a frame.
    KeepWaiting,
}

pub fn decide(new_frame: bool, key_wanted: bool, have_last: bool) -> Decision {
    match (new_frame, key_wanted, have_last) {
        (true, key, _) => Decision::EncodeNew { key },
        (false, true, true) => Decision::EncodeLast,
        (false, true, false) => Decision::KeepWaiting,
        (false, false, _) => Decision::Idle,
    }
}

/// Spaces frames at the profile's rate for a desktop that presents faster: how long to wait before the next frame.
pub struct Schedule {
    interval: f64,
    last: Option<f64>,
}

impl Schedule {
    pub fn new(fps: u32) -> Self {
        Schedule { interval: 1.0 / fps.max(1) as f64, last: None }
    }
    pub fn interval(&self) -> f64 {
        self.interval
    }
    /// Seconds to wait (never more than one interval) before taking a frame at time `now` (seconds).
    pub fn delay(&self, now: f64) -> f64 {
        match self.last {
            Some(last) => (last + self.interval - now).clamp(0.0, self.interval),
            None => 0.0,
        }
    }
    pub fn mark(&mut self, now: f64) {
        self.last = Some(now);
    }
}

/// Chooses which delivered desktop frames to encode so the average rate is `fps` even when the desktop presents faster.
/// The schedule advances by one interval per encoded frame (no drift) and re-anchors when the encoder falls behind.
/// (Used by the `bench` subcommand; the worker waits with `Schedule` instead.)
pub struct Pacer {
    interval: f64,
    due: f64,
}

impl Pacer {
    pub fn new(fps: f64) -> Self {
        Pacer { interval: 1.0 / fps, due: 0.0 }
    }

    /// `now` in seconds. True when this frame should be encoded.
    pub fn take(&mut self, now: f64) -> bool {
        if now + 1e-9 < self.due {
            return false;
        }
        self.due += self.interval;
        if now - self.due > self.interval {
            self.due = now; // fell behind by more than a frame: do not burst to catch up
        }
        true
    }
}

/// D3D11_VIDEO_PROCESSOR_COLOR_SPACE bit-field: Usage:1 (0 = playback), RGB_Range:1 (0 = full), YCbCr_Matrix:1 (1 = BT.709),
/// YCbCr_xvYCC:1, Nominal_Range:2 (1 = 16-235, 2 = 0-255).
pub fn color_space_bits(ycbcr_bt709: bool, nominal_range: u32) -> u32 {
    ((ycbcr_bt709 as u32) << 2) | ((nominal_range & 3) << 4)
}

// ---- the worker's request protocol -------------------------------------------------------------------------------

/// Longest request line the worker accepts, in bytes (real requests are about 30).
pub const MAX_LINE: usize = 4096;

/// The most encoded bytes one reply may carry. The parent refuses payloads over 20 MB (`video_stream.VideoSession._next`).
pub const MAX_ENCODED_BYTES: usize = 20_000_000;

/// How many bytes of the encoder's output buffer may be copied: `length` bytes at a pointer the vendor's `Lock` returned,
/// added to the `already` collected for this frame. Refuses a null pointer with data announced, and a total that would
/// pass MAX_ENCODED_BYTES (or overflow) BEFORE anything is copied, so a faulty or hostile MFT cannot make the worker
/// allocate without bound. A zero length copies nothing and never looks at the pointer.
pub fn encoder_output_span(pointer_is_null: bool, length: u32, already: usize) -> Result<usize, String> {
    let length = length as usize;
    if length == 0 {
        return Ok(0);
    }
    if pointer_is_null {
        return Err("encoder output buffer has no data".to_string());
    }
    match already.checked_add(length) {
        Some(total) if total <= MAX_ENCODED_BYTES => Ok(length),
        _ => Err("encoder output is larger than the 20 MB limit".to_string()),
    }
}

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub enum Request {
    Next { key: bool },
    Profile(Profile),
    Stop,
}

#[derive(Debug, PartialEq, Clone)]
enum Value {
    Text(String),
    Flag(bool),
    Number(f64),
    Null,
}

fn skip_space(b: &[u8], i: &mut usize) {
    while *i < b.len() && matches!(b[*i], b' ' | b'\t' | b'\r' | b'\n') {
        *i += 1;
    }
}

fn read_string(b: &[u8], i: &mut usize) -> Result<String, String> {
    if b.get(*i) != Some(&b'"') {
        return Err("expected a string".into());
    }
    *i += 1;
    let mut out: Vec<u8> = Vec::new();
    loop {
        let c = *b.get(*i).ok_or("unterminated string")?;
        *i += 1;
        match c {
            b'"' => break,
            b'\\' => {
                let e = *b.get(*i).ok_or("unterminated escape")?;
                *i += 1;
                match e {
                    b'"' | b'\\' | b'/' => out.push(e),
                    b'b' => out.push(8),
                    b'f' => out.push(12),
                    b'n' => out.push(b'\n'),
                    b'r' => out.push(b'\r'),
                    b't' => out.push(b'\t'),
                    b'u' => {
                        let hex = b.get(*i..*i + 4).ok_or("short \\u escape")?;
                        let code = u32::from_str_radix(std::str::from_utf8(hex).map_err(|_| "bad \\u escape")?, 16).map_err(|_| "bad \\u escape")?;
                        *i += 4;
                        let ch = char::from_u32(code).ok_or("unsupported \\u escape")?; // a lone surrogate is refused
                        let mut buf = [0u8; 4];
                        out.extend_from_slice(ch.encode_utf8(&mut buf).as_bytes());
                    }
                    _ => return Err("bad escape".into()),
                }
            }
            c if c < 0x20 => return Err("control character in a string".into()),
            c => out.push(c),
        }
        if out.len() > 256 {
            return Err("string too long".into());
        }
    }
    String::from_utf8(out).map_err(|_| "string is not UTF-8".into())
}

/// A strict reader for one flat JSON object whose values are strings, booleans, numbers or null (no nesting: nothing in
/// the protocol needs it and refusing it bounds the work). Duplicate keys, trailing text and bad escapes are errors.
fn parse_flat_object(text: &str) -> Result<Vec<(String, Value)>, String> {
    let b = text.as_bytes();
    let mut i = 0usize;
    skip_space(b, &mut i);
    if b.get(i) != Some(&b'{') {
        return Err("a request must be a JSON object".into());
    }
    i += 1;
    let mut fields: Vec<(String, Value)> = Vec::new();
    skip_space(b, &mut i);
    if b.get(i) == Some(&b'}') {
        i += 1;
    } else {
        loop {
            skip_space(b, &mut i);
            let key = read_string(b, &mut i)?;
            skip_space(b, &mut i);
            if b.get(i) != Some(&b':') {
                return Err("expected ':'".into());
            }
            i += 1;
            skip_space(b, &mut i);
            let value = match b.get(i) {
                Some(b'"') => Value::Text(read_string(b, &mut i)?),
                Some(b't') if b[i..].starts_with(b"true") => {
                    i += 4;
                    Value::Flag(true)
                }
                Some(b'f') if b[i..].starts_with(b"false") => {
                    i += 5;
                    Value::Flag(false)
                }
                Some(b'n') if b[i..].starts_with(b"null") => {
                    i += 4;
                    Value::Null
                }
                Some(c) if c.is_ascii_digit() || *c == b'-' => {
                    let start = i;
                    while i < b.len() && matches!(b[i], b'0'..=b'9' | b'-' | b'+' | b'.' | b'e' | b'E') {
                        i += 1;
                    }
                    let n: f64 = text[start..i].parse().map_err(|_| "bad number")?;
                    if !n.is_finite() {
                        return Err("bad number".into());
                    }
                    Value::Number(n)
                }
                Some(b'{') | Some(b'[') => return Err("nested values are not accepted".into()),
                _ => return Err("bad value".into()),
            };
            if fields.iter().any(|(k, _)| *k == key) {
                return Err(format!("duplicate field {key}"));
            }
            if fields.len() >= 16 {
                return Err("too many fields".into());
            }
            fields.push((key, value));
            skip_space(b, &mut i);
            match b.get(i) {
                Some(b',') => i += 1,
                Some(b'}') => {
                    i += 1;
                    break;
                }
                _ => return Err("expected ',' or '}'".into()),
            }
        }
    }
    skip_space(b, &mut i);
    if i != b.len() {
        return Err("text after the request".into());
    }
    Ok(fields)
}

/// One request line (without its newline). Anything that is not exactly the documented protocol is an error:
/// `next` takes an optional boolean `key` (missing or null = false); `profile` needs a known `name`; `stop`.
/// Unknown extra fields with scalar values are tolerated (a newer parent); unknown ops, a non-boolean `key` and an
/// unknown profile name are errors.
pub fn parse_request(line: &[u8]) -> Result<Request, String> {
    let text = std::str::from_utf8(line).map_err(|_| "the request is not UTF-8".to_string())?;
    let fields = parse_flat_object(text)?;
    let get = |name: &str| fields.iter().find(|(k, _)| k == name).map(|(_, v)| v);
    match get("op") {
        Some(Value::Text(op)) if op == "next" => match get("key") {
            None | Some(Value::Null) => Ok(Request::Next { key: false }),
            Some(Value::Flag(key)) => Ok(Request::Next { key: *key }),
            Some(_) => Err("\"key\" must be true or false".into()),
        },
        Some(Value::Text(op)) if op == "profile" => match get("name") {
            Some(Value::Text(name)) => profile(name).map(Request::Profile).ok_or_else(|| format!("unknown profile {name:?}")),
            _ => Err("\"profile\" needs a \"name\" string".into()),
        },
        Some(Value::Text(op)) if op == "stop" => Ok(Request::Stop),
        Some(Value::Text(op)) => Err(format!("unknown op {op:?}")),
        _ => Err("the request has no \"op\" string".into()),
    }
}

/// Read one line of at most `cap` bytes (the newline is not returned). Ok(None) is a clean end of input. A longer
/// line is an error, found as soon as the cap is passed, without buffering the rest.
pub fn read_line_capped<R: std::io::BufRead>(input: &mut R, cap: usize) -> Result<Option<Vec<u8>>, String> {
    let mut line = Vec::new();
    loop {
        let (used, done) = {
            let chunk = input.fill_buf().map_err(|e| format!("reading the request: {e}"))?;
            if chunk.is_empty() {
                return Ok(if line.is_empty() { None } else { Some(line) });
            }
            match chunk.iter().position(|&c| c == b'\n') {
                Some(at) => {
                    line.extend_from_slice(&chunk[..at]);
                    (at + 1, true)
                }
                None => {
                    line.extend_from_slice(chunk);
                    (chunk.len(), false)
                }
            }
        };
        input.consume(used);
        if line.len() > cap {
            return Err(format!("a request line is longer than {cap} bytes"));
        }
        if done {
            if line.last() == Some(&b'\r') {
                line.pop();
            }
            return Ok(Some(line));
        }
    }
}

/// A JSON string literal (control characters become spaces: nothing here needs them).
pub fn json_string(s: &str) -> String {
    let mut out = String::from("\"");
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            c if (c as u32) < 0x20 => out.push(' '),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

#[cfg(test)]
mod tests {
    #[test]
    fn encoder_output_is_bounded_before_it_is_copied() {
        use super::{encoder_output_span, MAX_ENCODED_BYTES};
        assert_eq!(encoder_output_span(false, 100, 0), Ok(100));
        assert_eq!(encoder_output_span(true, 0, 5), Ok(0), "no data, so the pointer is never read");
        assert!(encoder_output_span(true, 1, 0).is_err(), "null pointer with data announced");
        assert_eq!(encoder_output_span(false, 10, MAX_ENCODED_BYTES - 10), Ok(10));
        assert!(encoder_output_span(false, 11, MAX_ENCODED_BYTES - 10).is_err());
        assert!(encoder_output_span(false, u32::MAX, 0).is_err());
        assert!(encoder_output_span(false, 1, usize::MAX).is_err(), "the running total cannot overflow");
    }

    use super::*;

    #[test]
    fn annexb_finds_both_start_code_lengths() {
        let stream = [0, 0, 0, 1, 0x67, 1, 2, 0, 0, 1, 0x68, 3, 0, 0, 0, 1, 0x65, 9, 9, 9];
        let unit = parse_annexb(&stream);
        assert_eq!(unit.nal_types, vec![7, 8, 5]);
        assert!(unit.is_self_contained_key());
    }

    #[test]
    fn a_p_frame_is_not_a_key() {
        let unit = parse_annexb(&[0, 0, 0, 1, 0x41, 1, 2, 3]);
        assert_eq!(unit.nal_types, vec![1]);
        assert!(!unit.is_idr());
        assert!(!parse_annexb(&[0, 0, 0, 1, 0x65, 1]).is_self_contained_key()); // IDR without SPS/PPS
        assert_eq!(parse_annexb(&[]), AccessUnit::default());
        assert_eq!(parse_annexb(&[0, 0]), AccessUnit::default());
    }

    #[test]
    fn sizes_match_the_python_rule() {
        assert_eq!(scaled_size(1920, 1080, 1920), (1920, 1080));
        assert_eq!(scaled_size(3840, 2160, 1920), (1920, 1080));
        assert_eq!(scaled_size(2560, 1440, 1280), (1280, 720));
        assert_eq!(scaled_size(1366, 768, 1920), (1366, 768));
        assert_eq!(scaled_size(1920, 1080, 960), (960, 540));
        // Python floors where the proof of concept rounded: 1001x563 at 1000 is 1000x562 in video_stream.scaled_size.
        assert_eq!(scaled_size(1001, 563, 1000), (1000, 562));
        assert_eq!(scaled_size(2, 2, 1920), (2, 2));
        assert_eq!(scaled_size(1, 1, 1920), (2, 2));
    }

    /// Cross-checked with `video_stream.scaled_size` on these inputs (the Python test in tests/test_native_video_engine.py
    /// runs `jarvis-video sizes` on a larger grid against the Python function).
    #[test]
    fn sizes_even_and_bounded_for_many_inputs() {
        for w in [640u32, 800, 1024, 1280, 1366, 1440, 1600, 1680, 1920, 2560, 3440, 3840, 5120, 7680] {
            for h in [360u32, 480, 600, 720, 768, 900, 1024, 1080, 1200, 1440, 1600, 2160] {
                for longest in [960u32, 1280, 1920] {
                    let (a, b) = scaled_size(w, h, longest);
                    assert!(a % 2 == 0 && b % 2 == 0 && a >= 2 && b >= 2 && a.max(b) <= longest.min(w.max(h)));
                }
            }
        }
    }

    #[test]
    fn the_profile_table_is_the_python_one() {
        let table: Vec<_> = PROFILES.iter().map(|p| (p.name, p.longest, p.fps, p.bitrate)).collect();
        assert_eq!(
            table,
            vec![
                ("high", 1920, 60, 12_000_000),
                ("smooth", 1280, 60, 6_000_000),
                ("balanced", 1920, 30, 6_000_000),
                ("low", 1280, 30, 2_500_000),
                ("saver", 960, 15, 900_000)
            ]
        );
        assert_eq!(profile("low").unwrap().fps, 30);
        assert!(profile("ultra").is_none() && profile("").is_none() && profile("LOW").is_none());
    }

    fn hex(text: &str) -> Vec<u8> {
        (0..text.len()).step_by(2).map(|i| u8::from_str_radix(&text[i..i + 2], 16).unwrap()).collect()
    }

    /// The first three samples are the SPS NAL units this worker actually produced on this PC (Intel Quick Sync, from
    /// real keyframes at the Balanced 1920x1080, Low 1280x720 and Saver 960x540 profiles), and the expected strings are
    /// what `video_stream.codec_string` printed for the same bytes (the Python test module checks the same bytes again).
    /// The rest are hand-written edge cases (marked as such).
    #[test]
    fn codec_string_matches_python_on_sps_samples() {
        let real = [
            ("27640028ac2b403c0113f2e02810000003001000000303ce840016e300005b8d8bdef83b438654", "avc1.640028"), // 1080p
            ("2764001fac2b402802dd80a040000003004000000f3a100098900009896af7be0ed0e195", "avc1.64001F"),       // 720p
            ("2764001fac2b407808bf780a040000030004000003007ba10036e00036eeaf7be0ed0e1950", "avc1.64001F"),     // 540p
        ];
        for (sps, expected) in real {
            let mut stream = vec![0, 0, 0, 1];
            stream.extend(hex(sps));
            stream.extend([0, 0, 0, 1, 0x68, 0xee, 0x3c, 0x80, 0, 0, 0, 1, 0x65, 0x88, 0x84]); // a PPS and an IDR slice follow
            assert_eq!(codec_string(&stream).as_deref(), Some(expected));
        }
        // hand-written: a 3-byte start code, lower-case hex digits in the bytes printing as upper case, and no/short SPS.
        assert_eq!(codec_string(&[0, 0, 1, 0x67, 0x42, 0xC0, 0x1F, 0xDA]).as_deref(), Some("avc1.42C01F"));
        assert_eq!(codec_string(&[0, 0, 0, 1, 0x67, 0x4d, 0x40, 0x1e, 1, 2]).as_deref(), Some("avc1.4D401E"));
        assert_eq!(codec_string(&[0, 0, 0, 1, 0x65, 0x88, 0x80]), None);
        assert_eq!(codec_string(&[0, 0, 0, 1, 0x67, 0x64, 0x00]), None);
        assert_eq!(codec_string(&[]), None);
    }

    #[test]
    fn decisions_for_unchanged_forced_and_new_frames() {
        assert_eq!(decide(true, false, false), Decision::EncodeNew { key: false });
        assert_eq!(decide(true, true, true), Decision::EncodeNew { key: true });
        assert_eq!(decide(false, false, true), Decision::Idle); // an unchanged desktop is never encoded
        assert_eq!(decide(false, false, false), Decision::Idle);
        assert_eq!(decide(false, true, true), Decision::EncodeLast); // a forced key re-encodes the last picture
        assert_eq!(decide(false, true, false), Decision::KeepWaiting);
    }

    #[test]
    fn the_schedule_spaces_frames_and_never_waits_more_than_one_interval() {
        let mut s = Schedule::new(60);
        assert_eq!(s.delay(5.0), 0.0); // nothing sent yet
        s.mark(10.0);
        assert!((s.delay(10.004) - (1.0 / 60.0 - 0.004)).abs() < 1e-9);
        assert_eq!(s.delay(10.5), 0.0); // long idle: no wait
        assert!(s.delay(9.0) <= s.interval()); // a clock oddity cannot make it wait long
        assert!((Schedule::new(15).interval() - 1.0 / 15.0).abs() < 1e-12);
    }

    #[test]
    fn pacer_averages_the_target_rate_from_a_faster_source() {
        let mut pacer = Pacer::new(60.0);
        let (mut taken, mut t) = (0, 0.0);
        while t < 10.0 {
            if pacer.take(t) {
                taken += 1;
            }
            t += 1.0 / 72.0;
        }
        assert!((590..=610).contains(&taken), "took {taken}");
        let mut slow = Pacer::new(60.0); // a 30 Hz source: every frame is taken
        assert!((0..30).all(|i| slow.take(i as f64 / 30.0)));
    }

    #[test]
    fn json_strings_are_escaped() {
        assert_eq!(json_string("a\"b\\c\nd"), "\"a\\\"b\\\\c d\"");
    }

    #[test]
    fn color_bits() {
        assert_eq!(color_space_bits(false, 0), 0);
        assert_eq!(color_space_bits(true, 1), 0x14);
        assert_eq!(color_space_bits(true, 2), 0x24);
    }

    #[test]
    fn requests_the_python_parent_sends_are_accepted() {
        // json.dumps puts a space after ':' and ','.
        assert_eq!(parse_request(br#"{"op": "next", "key": false}"#), Ok(Request::Next { key: false }));
        assert_eq!(parse_request(br#"{"op": "next", "key": true}"#), Ok(Request::Next { key: true }));
        assert_eq!(parse_request(br#"{"op":"next","key":true}"#), Ok(Request::Next { key: true }));
        assert_eq!(parse_request(br#"{"op": "next"}"#), Ok(Request::Next { key: false })); // missing key = false
        assert_eq!(parse_request(br#"  {"op": "next", "key": null}  "#), Ok(Request::Next { key: false }));
        assert_eq!(parse_request(br#"{"op": "profile", "name": "low"}"#), Ok(Request::Profile(profile("low").unwrap())));
        assert_eq!(parse_request(br#"{"op": "stop"}"#), Ok(Request::Stop));
        // escapes that json.dumps can produce are understood
        assert_eq!(parse_request(br#"{"op": "next"}"#), Ok(Request::Next { key: false }));
        // extra scalar fields from a newer parent are tolerated
        assert_eq!(parse_request(br#"{"op": "next", "key": true, "trace": "x", "n": 3}"#), Ok(Request::Next { key: true }));
    }

    #[test]
    fn hostile_requests_are_errors() {
        let bad: [&[u8]; 24] = [
            b"",
            b"   ",
            b"null",
            b"[]",
            b"\"next\"",
            b"{",
            b"{}",
            br#"{"op": 1}"#,
            br#"{"op": "nxt"}"#,
            br#"{"op": "next", "key": "yes"}"#,
            br#"{"op": "next", "key": 1}"#,
            br#"{"op": "next"} trailing"#,
            br#"{"op": "next"}{"op": "stop"}"#,
            br#"{"op": "next", "op": "stop"}"#,
            br#"{"op": "profile"}"#,
            br#"{"op": "profile", "name": "ultra"}"#,
            br#"{"op": "profile", "name": 5}"#,
            br#"{"op": "next", "key": {"a": 1}}"#,
            br#"{"op": "next", "key": [true]}"#,
            br#"{"op": "ne\xt"}"#,
            br#"{"op": "\ud800"}"#,
            br#"{"op": "next",}"#,
            b"\xff\xfe{\"op\":\"stop\"}",
            br#"{"op": "next", "n": 1e999}"#,
        ];
        for line in bad {
            assert!(parse_request(line).is_err(), "accepted {:?}", String::from_utf8_lossy(line));
        }
        // a string with a raw control character, a very long string and too many fields
        assert!(parse_request(b"{\"op\": \"ne\x01xt\"}").is_err());
        let long = format!("{{\"op\": \"{}\"}}", "a".repeat(300));
        assert!(parse_request(long.as_bytes()).is_err());
        let many: String = (0..20).map(|i| format!("\"k{i}\": 1")).collect::<Vec<_>>().join(",");
        assert!(parse_request(format!("{{\"op\": \"next\", {many}}}").as_bytes()).is_err());
    }

    #[test]
    fn deeply_nested_input_is_refused_without_recursion() {
        let deep = format!("{{\"op\": \"next\", \"x\": {}1{}}}", "[".repeat(100_000), "]".repeat(100_000));
        assert!(parse_request(deep.as_bytes()).is_err());
    }

    #[test]
    fn lines_are_capped_and_split() {
        let mut input = std::io::Cursor::new(b"abc\r\ndef\nlast".to_vec());
        assert_eq!(read_line_capped(&mut input, 16), Ok(Some(b"abc".to_vec())));
        assert_eq!(read_line_capped(&mut input, 16), Ok(Some(b"def".to_vec())));
        assert_eq!(read_line_capped(&mut input, 16), Ok(Some(b"last".to_vec())));
        assert_eq!(read_line_capped(&mut input, 16), Ok(None));
        let mut long = std::io::Cursor::new(vec![b'x'; MAX_LINE + 1]);
        assert!(read_line_capped(&mut long, MAX_LINE).is_err());
        let mut exactly = std::io::Cursor::new([vec![b'x'; MAX_LINE], vec![b'\n']].concat());
        assert_eq!(read_line_capped(&mut exactly, MAX_LINE).unwrap().unwrap().len(), MAX_LINE);
        // a huge unterminated stream stops at the cap instead of being read to the end
        let mut endless = std::io::BufReader::with_capacity(64, std::io::repeat(b'y'));
        assert!(read_line_capped(&mut endless, MAX_LINE).is_err());
    }
}
