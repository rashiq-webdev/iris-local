//! Shared, dependency-free helpers for the Jarvis native workers: latency statistics and the length-prefixed
//! message framing the supervised workers use on stdin/stdout (the same shape as the Python video worker).

use std::io::{self, Read, Write};

/// Longest header a message may carry. Anything bigger is a protocol error, never an allocation.
pub const MAX_HEADER: usize = 64 * 1024;
/// Longest payload a message may carry (a 4K intra frame is well under this).
pub const MAX_PAYLOAD: usize = 64 * 1024 * 1024;

/// Write `4-byte big-endian header length | JSON header | payload`. The header must already contain `"size"`.
pub fn write_message<W: Write>(out: &mut W, header: &str, payload: &[u8]) -> io::Result<()> {
    if header.len() > MAX_HEADER || payload.len() > MAX_PAYLOAD {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "message too large"));
    }
    out.write_all(&(header.len() as u32).to_be_bytes())?;
    out.write_all(header.as_bytes())?;
    out.write_all(payload)?;
    out.flush()
}

/// Read one message header (as text) and return it with the declared payload size left to the caller.
/// Bounds are checked before any buffer is allocated.
pub fn read_header<R: Read>(input: &mut R) -> io::Result<String> {
    let mut len = [0u8; 4];
    input.read_exact(&mut len)?;
    let len = u32::from_be_bytes(len) as usize;
    if len == 0 || len > MAX_HEADER {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "bad header length"));
    }
    let mut buf = vec![0u8; len];
    input.read_exact(&mut buf)?;
    String::from_utf8(buf).map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "header is not UTF-8"))
}

/// Collects durations (milliseconds) and reports p50/p95/p99, like the Python baseline does.
#[derive(Default, Clone)]
pub struct Stats {
    samples: Vec<f64>,
}

impl Stats {
    pub fn push(&mut self, ms: f64) {
        if ms.is_finite() && ms >= 0.0 {
            self.samples.push(ms);
        }
    }

    pub fn len(&self) -> usize {
        self.samples.len()
    }

    pub fn is_empty(&self) -> bool {
        self.samples.is_empty()
    }

    fn pick(sorted: &[f64], q: f64) -> f64 {
        let idx = ((q * sorted.len() as f64).ceil() as usize).clamp(1, sorted.len()) - 1;
        sorted[idx]
    }

    /// `{"n":..,"p50":..,"p95":..,"p99":..,"mean":..,"max":..}` (nulls when empty).
    pub fn json(&self) -> String {
        if self.samples.is_empty() {
            return r#"{"n":0,"p50":null,"p95":null,"p99":null,"mean":null,"max":null}"#.to_string();
        }
        let mut sorted = self.samples.clone();
        sorted.sort_by(|a, b| a.partial_cmp(b).unwrap());
        let mean = sorted.iter().sum::<f64>() / sorted.len() as f64;
        format!(
            r#"{{"n":{},"p50":{:.3},"p95":{:.3},"p99":{:.3},"mean":{:.3},"max":{:.3}}}"#,
            sorted.len(),
            Self::pick(&sorted, 0.50),
            Self::pick(&sorted, 0.95),
            Self::pick(&sorted, 0.99),
            mean,
            sorted[sorted.len() - 1]
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn framing_round_trips() {
        let mut wire = Vec::new();
        write_message(&mut wire, r#"{"type":"frame","size":3}"#, b"abc").unwrap();
        let mut cursor = io::Cursor::new(wire);
        assert_eq!(read_header(&mut cursor).unwrap(), r#"{"type":"frame","size":3}"#);
        let mut payload = [0u8; 3];
        cursor.read_exact(&mut payload).unwrap();
        assert_eq!(&payload, b"abc");
    }

    #[test]
    fn hostile_lengths_are_refused_without_allocating() {
        for bad in [0u32, (MAX_HEADER as u32) + 1, u32::MAX] {
            let mut cursor = io::Cursor::new(bad.to_be_bytes().to_vec());
            assert!(read_header(&mut cursor).is_err());
        }
        let mut out = Vec::new();
        assert!(write_message(&mut out, &"x".repeat(MAX_HEADER + 1), b"").is_err());
    }

    #[test]
    fn truncated_messages_are_errors() {
        let mut cursor = io::Cursor::new(vec![0, 0, 0, 9, b'{']);
        assert!(read_header(&mut cursor).is_err());
    }

    #[test]
    fn percentiles_match_the_python_rule() {
        let mut stats = Stats::default();
        for value in 1..=100 {
            stats.push(value as f64);
        }
        stats.push(f64::NAN);
        assert_eq!(stats.len(), 100);
        let json = stats.json();
        assert!(json.contains(r#""p50":50.000"#) && json.contains(r#""p95":95.000"#) && json.contains(r#""p99":99.000"#));
        assert_eq!(Stats::default().json(), r#"{"n":0,"p50":null,"p95":null,"p99":null,"mean":null,"max":null}"#);
    }
}
