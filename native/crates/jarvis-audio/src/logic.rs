//! The parts of the audio worker that need no Windows API, so they can be tested without a sound card: the record framing,
//! float to 16-bit conversion, 20 ms packetising, and the pull/pacing rules shared with the Python workers.

pub const RATE: u32 = 48_000;
pub const CHANNELS: usize = 2;
/// Opus frame: 20 ms at 48 kHz.
pub const FRAME: usize = 960;
/// Largest record the supervisor accepts (jarvis_core/audio_stream.py MAX_RECORD).
pub const MAX_RECORD: usize = 8192;
/// Without any audio for this long a waiting consumer gets an empty record ("silence", not "hung").
pub const SILENCE_AFTER_MS: u128 = 100;
/// A gap longer than this between captured packets resets the encoder (partial PCM and codec look-ahead are dropped).
pub const GAP_RESET_MS: u128 = 100;
/// A packet whose first sample is older than 80 ms when we read it is stale and is dropped (units of 100 ns).
pub const STALE_100NS: i64 = 800_000;

pub const FLAG_DISCONTINUITY: u32 = 1;
pub const FLAG_TIMESTAMP_ERROR: u32 = 4;

/// `4-byte big-endian length | data`. Oversized records are refused, exactly like the Python reader refuses them.
pub fn frame_record(data: &[u8]) -> Result<Vec<u8>, &'static str> {
    if data.len() > MAX_RECORD {
        return Err("oversized audio record");
    }
    let mut out = Vec::with_capacity(4 + data.len());
    out.extend_from_slice(&(data.len() as u32).to_be_bytes());
    out.extend_from_slice(data);
    Ok(out)
}

/// `4-byte big-endian sequence | Opus packet`.
pub fn packet_record(seq: u32, packet: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(4 + packet.len());
    out.extend_from_slice(&seq.to_be_bytes());
    out.extend_from_slice(packet);
    out
}

pub fn hello_json() -> String {
    format!(
        r#"{{"type":"config","codec":"opus","sampleRate":{RATE},"numberOfChannels":{CHANNELS},"samples":{FRAME},"description":""}}"#
    )
}

pub fn error_json(message: &str) -> String {
    let clean: String = message.chars().filter(|c| !c.is_control() && *c != '"' && *c != '\\').take(120).collect();
    format!(r#"{{"error":"{clean}"}}"#)
}

/// float samples (-1..1) to 16-bit, truncating like numpy's `astype(int16)` after `clip(x * 32768, -32768, 32767)`.
pub fn f32_to_i16(src: &[f32], dst: &mut Vec<i16>) {
    dst.extend(src.iter().map(|&x| (x * 32768.0).clamp(-32768.0, 32767.0) as i16));
}

/// Collects interleaved stereo samples and hands out whole 20 ms blocks.
#[derive(Default)]
pub struct Packetizer {
    pending: Vec<i16>,
}

impl Packetizer {
    pub fn push(&mut self, pcm: &[i16], mut emit: impl FnMut(&[i16])) {
        self.pending.extend_from_slice(pcm);
        let block = FRAME * CHANNELS;
        let whole = self.pending.len() / block * block;
        for chunk in self.pending[..whole].chunks_exact(block) {
            emit(chunk);
        }
        self.pending.drain(..whole);
    }

    pub fn clear(&mut self) {
        self.pending.clear();
    }

    #[cfg(test)]
    pub fn pending_frames(&self) -> usize {
        self.pending.len() / CHANNELS
    }
}

pub fn is_stale(now_100ns: i64, stamp_100ns: u64, flags: u32) -> bool {
    flags & FLAG_TIMESTAMP_ERROR == 0 && now_100ns - stamp_100ns as i64 > STALE_100NS
}

/// What the pull loop does with a freshly encoded packet or an idle moment. `wanted` mirrors the Python `threading.Event`:
/// several "N" requests that arrive before a reply collapse into one wish, and a packet produced while nobody waits is discarded.
pub struct Pacing {
    pub seq: u32,
    last_reply_ms: u128,
    last_sample_ms: u128,
}

impl Pacing {
    pub fn new(now_ms: u128) -> Self {
        Pacing { seq: 0, last_reply_ms: now_ms, last_sample_ms: now_ms }
    }

    /// True when captured audio arrived after a gap, so the encoder must restart.
    pub fn gap_since_last_audio(&mut self, now_ms: u128, discontinuity: bool) -> bool {
        let gap = discontinuity || now_ms.saturating_sub(self.last_sample_ms) > GAP_RESET_MS;
        self.last_sample_ms = now_ms;
        gap
    }

    /// A packet is ready: its sequence number if a consumer was waiting (and now is not), else it is dropped.
    pub fn on_packet(&mut self, now_ms: u128, wanted: &mut bool) -> Option<u32> {
        let seq = self.seq;
        self.seq = self.seq.wrapping_add(1);
        if *wanted {
            *wanted = false;
            self.last_reply_ms = now_ms;
            Some(seq)
        } else {
            None
        }
    }

    /// Nothing to send: after 100 ms of waiting the consumer gets an empty record.
    pub fn on_idle(&mut self, now_ms: u128, wanted: &mut bool) -> bool {
        if *wanted && now_ms.saturating_sub(self.last_reply_ms) > SILENCE_AFTER_MS {
            *wanted = false;
            self.last_reply_ms = now_ms;
            true
        } else {
            false
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn record_framing_matches_the_python_reader() {
        assert_eq!(frame_record(b"abc").unwrap(), vec![0, 0, 0, 3, b'a', b'b', b'c']);
        assert_eq!(frame_record(b"").unwrap(), vec![0, 0, 0, 0]);
        assert!(frame_record(&vec![0u8; MAX_RECORD + 1]).is_err());
        assert!(frame_record(&vec![0u8; MAX_RECORD]).is_ok());
        assert_eq!(packet_record(0x01020304, b"x"), vec![1, 2, 3, 4, b'x']);
    }

    #[test]
    fn hello_is_the_opus_config_the_phone_expects() {
        let hello = hello_json();
        for part in [r#""type":"config""#, r#""codec":"opus""#, r#""sampleRate":48000"#, r#""numberOfChannels":2"#, r#""samples":960"#, r#""description":"""#] {
            assert!(hello.contains(part), "{part} missing from {hello}");
        }
    }

    #[test]
    fn errors_cannot_break_the_json() {
        assert_eq!(error_json("bad \"thing\"\n\\"), r#"{"error":"bad thing"}"#);
    }

    #[test]
    fn conversion_clips_and_truncates_like_numpy() {
        let mut out = Vec::new();
        f32_to_i16(&[0.0, 0.5, -0.5, 1.0, -1.0, 2.0, -2.0, 0.00001], &mut out);
        assert_eq!(out, vec![0, 16384, -16384, 32767, -32768, 32767, -32768, 0]);
    }

    #[test]
    fn packetizer_emits_whole_20ms_blocks_and_keeps_the_rest() {
        let mut p = Packetizer::default();
        let mut blocks = 0;
        p.push(&vec![1i16; 1000 * 2], |b| {
            assert_eq!(b.len(), FRAME * CHANNELS);
            blocks += 1;
        });
        assert_eq!((blocks, p.pending_frames()), (1, 40));
        p.push(&vec![1i16; 1880 * 2], |_| blocks += 1);
        assert_eq!((blocks, p.pending_frames()), (3, 0));
        p.push(&vec![1i16; 100], |_| blocks += 1);
        p.clear();
        assert_eq!(p.pending_frames(), 0);
    }

    #[test]
    fn stale_packets_are_dropped_unless_the_timestamp_is_unreliable() {
        assert!(is_stale(10_000_000, 1_000_000, 0));
        assert!(!is_stale(10_000_000, 9_500_000, 0));
        assert!(!is_stale(10_000_000, 1_000_000, FLAG_TIMESTAMP_ERROR));
    }

    #[test]
    fn packets_without_a_waiting_consumer_are_discarded_but_numbered() {
        let mut p = Pacing::new(0);
        let mut wanted = false;
        assert_eq!(p.on_packet(1, &mut wanted), None);
        wanted = true;
        assert_eq!(p.on_packet(2, &mut wanted), Some(1));
        assert!(!wanted);
        assert_eq!(p.on_packet(3, &mut wanted), None);
        assert_eq!(p.seq, 3);
    }

    #[test]
    fn silence_is_reported_after_100ms_of_waiting_only() {
        let mut p = Pacing::new(0);
        let mut wanted = true;
        assert!(!p.on_idle(100, &mut wanted));
        assert!(p.on_idle(101, &mut wanted));
        assert!(!wanted);
        assert!(!p.on_idle(500, &mut wanted), "nothing is sent when nobody asked");
    }

    #[test]
    fn a_gap_or_discontinuity_restarts_the_encoder() {
        let mut p = Pacing::new(0);
        assert!(!p.gap_since_last_audio(20, false));
        assert!(p.gap_since_last_audio(40, true));
        assert!(p.gap_since_last_audio(300, false));
        assert!(!p.gap_since_last_audio(310, false));
    }
}
