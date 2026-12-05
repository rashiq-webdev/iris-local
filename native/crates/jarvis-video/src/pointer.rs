//! The mouse pointer, pure parts (no Windows calls): turn a Desktop Duplication pointer shape into pixels the GPU
//! composites onto the desktop copy, and decide where (and whether) it is drawn.
//!
//! Desktop Duplication frames never contain the pointer; it arrives separately as a position and a shape:
//!
//! * `MONOCHROME` (1): two 1-bit masks stacked in one bitmap (AND mask first, XOR mask below; the reported height is
//!   twice the cursor's). Per pixel `result = (screen AND and) XOR xor`, which is: and=0,xor=0 black; and=0,xor=1 white;
//!   and=1,xor=0 the screen unchanged; and=1,xor=1 the screen inverted.
//! * `COLOR` (2): 32-bit BGRA with straight (not premultiplied) alpha.
//! * `MASKED_COLOR` (4): 32-bit BGRA whose alpha byte is a mask: 0x00 means "replace the screen with this colour",
//!   0xFF means "XOR the screen with this colour".
//!
//! The GPU draws two layers from these pixels (see gpu.rs): a `color` layer with ordinary alpha blending and, only when
//! the shape inverts the screen, an `invert` layer whose per-channel value (0 or 255) selects the channels to invert.
//! Inverting a channel is exactly XOR with 0xFF, and XOR with 0x00 changes nothing, so monochrome and the common
//! masked-colour cursors are exact. A masked-colour XOR value that is neither 0x00 nor 0xFF per channel is approximated
//! (channel values of 128 and above invert, below 128 leave the screen alone); the blend hardware has no general XOR.

/// DXGI_OUTDUPL_POINTER_SHAPE_TYPE values.
pub const SHAPE_MONOCHROME: u32 = 1;
pub const SHAPE_COLOR: u32 = 2;
pub const SHAPE_MASKED_COLOR: u32 = 4;

/// Largest shape buffer accepted from the driver (Windows cursors are at most 128x128 BGRA = 64 KiB; the
/// accessibility "huge" sizes stay under 512x512 = 1 MiB). A bigger one is refused and no pointer is drawn.
pub const MAX_SHAPE_BYTES: usize = 1 << 20;
/// Largest cursor edge in pixels accepted.
pub const MAX_EDGE: u32 = 512;

/// A decoded cursor: BGRA, straight alpha, `width * height * 4` bytes, plus an optional inversion layer of the same size.
#[derive(Debug, PartialEq, Eq, Clone)]
pub struct CursorImage {
    pub width: u32,
    pub height: u32,
    pub color: Vec<u8>,
    /// Per-channel inversion coverage (each of B, G, R is 0 or 255; A is 255). None when nothing inverts the screen.
    pub invert: Option<Vec<u8>>,
}

fn rows_fit(pitch: u32, rows: u32, row_bytes: u32, len: usize) -> Result<(), String> {
    if pitch < row_bytes {
        return Err(format!("pointer shape pitch {pitch} is smaller than a row ({row_bytes} bytes)"));
    }
    // The last row needs only row_bytes, the others the whole pitch.
    let need = (pitch as u64) * (rows.saturating_sub(1) as u64) + row_bytes as u64;
    if need > len as u64 {
        return Err(format!("pointer shape buffer holds {len} bytes but {need} are needed"));
    }
    Ok(())
}

/// Convert a driver shape (`kind`, reported `width`, `height`, `pitch`, bytes) to pixels. `height` is the value the
/// driver reports, so for MONOCHROME it is twice the visible height. Every size is validated against the buffer.
pub fn shape_to_pixels(kind: u32, width: u32, height: u32, pitch: u32, data: &[u8]) -> Result<CursorImage, String> {
    if width == 0 || height == 0 || width > MAX_EDGE || height > MAX_EDGE {
        return Err(format!("pointer shape size {width}x{height} is out of range"));
    }
    if data.len() > MAX_SHAPE_BYTES {
        return Err("pointer shape buffer is too large".into());
    }
    let (w, h) = (width as usize, height as usize);
    match kind {
        SHAPE_MONOCHROME => {
            if height % 2 != 0 {
                return Err("a monochrome pointer shape must have an even height".into());
            }
            let h = h / 2;
            rows_fit(pitch, height, width.div_ceil(8), data.len())?;
            let mut color = vec![0u8; w * h * 4];
            let mut invert = vec![0u8; w * h * 4];
            let mut any_invert = false;
            let bit = |row: usize, x: usize| (data[row * pitch as usize + x / 8] >> (7 - (x % 8))) & 1;
            for y in 0..h {
                for x in 0..w {
                    let (and, xor) = (bit(y, x), bit(y + h, x));
                    let i = (y * w + x) * 4;
                    match (and, xor) {
                        (0, 0) => color[i..i + 4].copy_from_slice(&[0, 0, 0, 255]),
                        (0, _) => color[i..i + 4].copy_from_slice(&[255, 255, 255, 255]),
                        (_, 0) => {} // the screen shows through
                        _ => {
                            invert[i..i + 4].copy_from_slice(&[255, 255, 255, 255]);
                            any_invert = true;
                        }
                    }
                }
            }
            Ok(CursorImage { width, height: h as u32, color, invert: any_invert.then_some(invert) })
        }
        SHAPE_COLOR | SHAPE_MASKED_COLOR => {
            rows_fit(pitch, height, width * 4, data.len())?;
            let mut color = vec![0u8; w * h * 4];
            let mut invert = vec![0u8; w * h * 4];
            let mut any_invert = false;
            for y in 0..h {
                let row = &data[y * pitch as usize..y * pitch as usize + w * 4];
                for x in 0..w {
                    let px = &row[x * 4..x * 4 + 4];
                    let i = (y * w + x) * 4;
                    if kind == SHAPE_COLOR {
                        color[i..i + 4].copy_from_slice(px);
                    } else if px[3] < 128 {
                        // mask 0x00: replace the screen with the colour, fully opaque
                        color[i..i + 3].copy_from_slice(&px[..3]);
                        color[i + 3] = 255;
                    } else {
                        // mask 0xFF: XOR. Invert the channels whose XOR value is high; low channels leave the screen alone.
                        let cover = [px[0] >= 128, px[1] >= 128, px[2] >= 128];
                        if cover.iter().any(|c| *c) {
                            for (c, on) in cover.iter().enumerate() {
                                invert[i + c] = if *on { 255 } else { 0 };
                            }
                            invert[i + 3] = 255;
                            any_invert = true;
                        }
                    }
                }
            }
            Ok(CursorImage { width, height, color, invert: any_invert.then_some(invert) })
        }
        other => Err(format!("unknown pointer shape type {other}")),
    }
}

/// A rectangle in desktop-output pixels, left/top inclusive, right/bottom exclusive.
#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub struct Rect {
    pub left: i32,
    pub top: i32,
    pub right: i32,
    pub bottom: i32,
}

/// The part of a `w` x `h` box with its top-left at (`x`, `y`) that lies inside a `bw` x `bh` output; None when none of it does.
pub fn clip(x: i32, y: i32, w: u32, h: u32, bw: u32, bh: u32) -> Option<Rect> {
    let (x, y) = (x as i64, y as i64);
    let rect = Rect {
        left: x.max(0).min(i32::MAX as i64) as i32,
        top: y.max(0).min(i32::MAX as i64) as i32,
        right: (x + w as i64).min(bw as i64).max(i32::MIN as i64) as i32,
        bottom: (y + h as i64).min(bh as i64).max(i32::MIN as i64) as i32,
    };
    (rect.left < rect.right && rect.top < rect.bottom).then_some(rect)
}

/// Where the pointer is drawn: its top-left on the output (for Desktop Duplication that is the reported position, the
/// hot-spot is already subtracted by Windows) and the part of it that is on the output.
#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub struct Placement {
    pub x: i32,
    pub y: i32,
    pub clipped: Rect,
}

/// `Some` when the pointer must be drawn: it is visible, a shape is known and at least one pixel is on the output.
pub fn placement(visible: bool, position: (i32, i32), shape_size: Option<(u32, u32)>, output: (u32, u32)) -> Option<Placement> {
    if !visible {
        return None;
    }
    let (w, h) = shape_size?;
    let clipped = clip(position.0, position.1, w, h, output.0, output.1)?;
    Some(Placement { x: position.0, y: position.1, clipped })
}

#[cfg(test)]
mod tests {
    use super::*;

    const B: [u8; 4] = [0, 0, 0, 255];
    const W: [u8; 4] = [255, 255, 255, 255];
    const NONE: [u8; 4] = [0, 0, 0, 0];

    /// A monochrome shape from rows of "and" and "xor" strings ('0'/'1'), stacked AND first, one byte per 8 pixels.
    fn mono(and: &[&str], xor: &[&str]) -> (u32, u32, u32, Vec<u8>) {
        let width = and[0].len() as u32;
        let pitch = width.div_ceil(8);
        let mut data = Vec::new();
        for rows in [and, xor] {
            for row in rows {
                let mut bytes = vec![0u8; pitch as usize];
                for (x, c) in row.chars().enumerate() {
                    if c == '1' {
                        bytes[x / 8] |= 0x80 >> (x % 8);
                    }
                }
                data.extend(bytes);
            }
        }
        (width, (and.len() * 2) as u32, pitch, data)
    }

    fn pixel(v: &[u8], width: u32, x: u32, y: u32) -> [u8; 4] {
        let i = ((y * width + x) * 4) as usize;
        [v[i], v[i + 1], v[i + 2], v[i + 3]]
    }

    #[test]
    fn monochrome_has_four_cases_and_the_reported_height_is_doubled() {
        // one row of four pixels: black, white, transparent, invert
        let (w, h, pitch, data) = mono(&["0011"], &["0101"]);
        let image = shape_to_pixels(SHAPE_MONOCHROME, w, h, pitch, &data).unwrap();
        assert_eq!((image.width, image.height), (4, 1));
        assert_eq!(pixel(&image.color, 4, 0, 0), B);
        assert_eq!(pixel(&image.color, 4, 1, 0), W);
        assert_eq!(pixel(&image.color, 4, 2, 0), NONE);
        assert_eq!(pixel(&image.color, 4, 3, 0), NONE);
        let invert = image.invert.expect("one pixel inverts the screen");
        assert_eq!(pixel(&invert, 4, 3, 0), W);
        assert_eq!(pixel(&invert, 4, 0, 0), NONE);
        assert_eq!(pixel(&invert, 4, 2, 0), NONE);
    }

    #[test]
    fn monochrome_without_inversion_has_no_invert_layer_and_reads_across_bytes() {
        let and = ["1111111100", "0000000011"];
        let xor = ["0000000000", "1111111100"];
        let (w, h, pitch, data) = mono(&and, &xor);
        assert_eq!(pitch, 2);
        let image = shape_to_pixels(SHAPE_MONOCHROME, w, h, pitch, &data).unwrap();
        assert!(image.invert.is_none());
        assert_eq!((image.width, image.height), (10, 2));
        assert_eq!(pixel(&image.color, 10, 0, 0), NONE); // and=1 xor=0
        assert_eq!(pixel(&image.color, 10, 8, 0), B); // and=0 xor=0, second byte
        assert_eq!(pixel(&image.color, 10, 0, 1), W); // and=0 xor=1
        assert_eq!(pixel(&image.color, 10, 9, 1), NONE);
    }

    #[test]
    fn monochrome_respects_the_pitch_padding() {
        let (w, h, _, mut data) = mono(&["10", "01"], &["00", "00"]);
        // pitch 4 instead of 1: rows are spaced four bytes apart
        let mut padded = vec![0u8; 4 * 4];
        for (row, byte) in data.drain(..).enumerate() {
            padded[row * 4] = byte;
        }
        let image = shape_to_pixels(SHAPE_MONOCHROME, w, h, 4, &padded).unwrap();
        assert_eq!(pixel(&image.color, 2, 0, 0), NONE);
        assert_eq!(pixel(&image.color, 2, 1, 0), B);
        assert_eq!(pixel(&image.color, 2, 0, 1), B);
        assert_eq!(pixel(&image.color, 2, 1, 1), NONE);
    }

    #[test]
    fn color_is_copied_with_straight_alpha_and_row_pitch() {
        // 2x2 BGRA, pitch 12 (4 bytes of padding per row)
        let mut data = vec![0xEEu8; 12 * 2];
        data[0..8].copy_from_slice(&[1, 2, 3, 255, 4, 5, 6, 128]);
        data[12..20].copy_from_slice(&[7, 8, 9, 0, 10, 11, 12, 255]);
        let image = shape_to_pixels(SHAPE_COLOR, 2, 2, 12, &data).unwrap();
        assert_eq!(image.color, vec![1, 2, 3, 255, 4, 5, 6, 128, 7, 8, 9, 0, 10, 11, 12, 255]);
        assert!(image.invert.is_none());
    }

    #[test]
    fn masked_color_replaces_where_the_mask_is_zero_and_inverts_where_it_is_ff() {
        // pixel 0: mask 00, red -> opaque red; pixel 1: mask FF colour white -> invert all channels;
        // pixel 2: mask FF colour black -> unchanged; pixel 3: mask FF colour 00,FF,00 (BGR) -> invert green only
        let data = vec![0, 0, 255, 0x00, 255, 255, 255, 0xFF, 0, 0, 0, 0xFF, 0, 255, 0, 0xFF];
        let image = shape_to_pixels(SHAPE_MASKED_COLOR, 4, 1, 16, &data).unwrap();
        assert_eq!(pixel(&image.color, 4, 0, 0), [0, 0, 255, 255]);
        assert_eq!(pixel(&image.color, 4, 1, 0), NONE);
        assert_eq!(pixel(&image.color, 4, 2, 0), NONE);
        let invert = image.invert.unwrap();
        assert_eq!(pixel(&invert, 4, 0, 0), NONE);
        assert_eq!(pixel(&invert, 4, 1, 0), W);
        assert_eq!(pixel(&invert, 4, 2, 0), NONE);
        assert_eq!(pixel(&invert, 4, 3, 0), [0, 255, 0, 255]);
    }

    #[test]
    fn bad_shapes_are_refused_not_read_out_of_bounds() {
        let data = vec![0u8; 64];
        assert!(shape_to_pixels(SHAPE_COLOR, 0, 4, 16, &data).is_err());
        assert!(shape_to_pixels(SHAPE_COLOR, 4, 0, 16, &data).is_err());
        assert!(shape_to_pixels(SHAPE_COLOR, MAX_EDGE + 1, 1, 4 * (MAX_EDGE + 1), &data).is_err());
        assert!(shape_to_pixels(SHAPE_COLOR, 4, 4, 8, &data).is_err(), "pitch below the row size");
        assert!(shape_to_pixels(SHAPE_COLOR, 4, 5, 16, &data).is_err(), "buffer shorter than the rows");
        assert!(shape_to_pixels(SHAPE_MONOCHROME, 8, 3, 1, &data).is_err(), "odd monochrome height");
        assert!(shape_to_pixels(SHAPE_MONOCHROME, 16, 4, 1, &data).is_err(), "pitch below the mask row");
        assert!(shape_to_pixels(3, 4, 4, 16, &data).is_err(), "unknown type");
        assert!(shape_to_pixels(SHAPE_COLOR, 2, 2, 8, &vec![0u8; MAX_SHAPE_BYTES + 1]).is_err());
        // a pitch near u32::MAX must not overflow
        assert!(shape_to_pixels(SHAPE_COLOR, 4, 400, u32::MAX, &data).is_err());
    }

    #[test]
    fn clipping_keeps_the_part_on_the_output() {
        assert_eq!(clip(10, 20, 32, 32, 1920, 1080), Some(Rect { left: 10, top: 20, right: 42, bottom: 52 }));
        assert_eq!(clip(-10, -5, 32, 32, 1920, 1080), Some(Rect { left: 0, top: 0, right: 22, bottom: 27 }));
        assert_eq!(clip(1910, 1070, 32, 32, 1920, 1080), Some(Rect { left: 1910, top: 1070, right: 1920, bottom: 1080 }));
        assert_eq!(clip(-32, 0, 32, 32, 1920, 1080), None, "touching the edge from outside draws nothing");
        assert_eq!(clip(1920, 0, 32, 32, 1920, 1080), None);
        assert_eq!(clip(0, 1080, 32, 32, 1920, 1080), None);
        assert_eq!(clip(i32::MIN, i32::MIN, 32, 32, 1920, 1080), None);
        assert_eq!(clip(i32::MAX, i32::MAX, 32, 32, 1920, 1080), None);
        assert_eq!(clip(0, 0, 0, 5, 1920, 1080), None);
    }

    #[test]
    fn placement_needs_visibility_a_shape_and_an_overlap() {
        let size = Some((32, 32));
        let on = placement(true, (100, 200), size, (1920, 1080)).unwrap();
        assert_eq!((on.x, on.y), (100, 200));
        assert_eq!(on.clipped, Rect { left: 100, top: 200, right: 132, bottom: 232 });
        assert!(placement(false, (100, 200), size, (1920, 1080)).is_none(), "hidden");
        assert!(placement(true, (100, 200), None, (1920, 1080)).is_none(), "no shape yet");
        assert!(placement(true, (3000, 200), size, (1920, 1080)).is_none(), "on another monitor");
        let edge = placement(true, (-8, -8), size, (1920, 1080)).unwrap();
        assert_eq!((edge.x, edge.y, edge.clipped.left, edge.clipped.top), (-8, -8, 0, 0));
    }
}
