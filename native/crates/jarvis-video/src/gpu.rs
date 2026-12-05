//! Direct3D 11 side: the device, DXGI Desktop Duplication and the GPU BGRA -> NV12 conversion (ID3D11VideoProcessor).
//! No pixel ever leaves the GPU here. Each `unsafe` block is one COM call (or a tiny group); the invariants are noted.

use std::mem::ManuallyDrop;

use windows::core::Interface;
use windows::Win32::Foundation::{HMODULE, RECT};
use windows::Win32::Graphics::Direct3D::D3D_DRIVER_TYPE_UNKNOWN;
use windows::Win32::Graphics::Direct3D10::ID3D10Multithread;
use windows::Win32::Graphics::Direct3D11::*;
use windows::Win32::Graphics::Dxgi::Common::{DXGI_FORMAT_NV12, DXGI_RATIONAL, DXGI_SAMPLE_DESC};
use windows::Win32::Graphics::Dxgi::*;

use crate::logic::{color_space_bits, scaled_size};
use crate::overlay::Overlay;

/// How many NV12 textures rotate between the converter and the encoder. The encoder reads a texture asynchronously,
/// so a texture is only rewritten after this many newer frames have been submitted (one frame is in flight at a time).
const POOL: usize = 6;

pub struct Frame {
    pub texture: ID3D11Texture2D,
    pub info: DXGI_OUTDUPL_FRAME_INFO,
    /// The mouse pointer would be drawn differently from the last encoded picture (moved, shown, hidden, new shape):
    /// worth a frame even when the desktop did not change.
    pub pointer_dirty: bool,
}

pub enum Acquired {
    Frame(Frame),
    Timeout,
}

/// The device, the duplication of one output and (once a frame has been kept) a GPU copy of the last picture.
pub struct Gpu {
    pub device: ID3D11Device,
    context: ID3D11DeviceContext,
    duplication: IDXGIOutputDuplication,
    video_device: ID3D11VideoDevice,
    video_context: ID3D11VideoContext,
    query: ID3D11Query,
    /// A GPU copy of the last encoded picture (BGRA), so a forced keyframe or a profile change on a still desktop can
    /// be produced without a new desktop frame. Never read back to the CPU.
    last: Option<ID3D11Texture2D>,
    /// Render-target view of `last`, for drawing the mouse pointer onto it.
    last_rtv: Option<ID3D11RenderTargetView>,
    overlay: Overlay,
    pub adapter_name: String,
    pub source: (u32, u32),
}

/// The scaler and its NV12 texture pool for one encoded size.
pub struct Pipeline {
    enumerator: ID3D11VideoProcessorEnumerator,
    processor: ID3D11VideoProcessor,
    pool: Vec<(ID3D11Texture2D, ID3D11VideoProcessorOutputView)>,
    next: usize,
    pub target: (u32, u32),
}

fn utf16_name(buf: &[u16]) -> String {
    let end = buf.iter().position(|&c| c == 0).unwrap_or(buf.len());
    String::from_utf16_lossy(&buf[..end])
}

impl Gpu {
    /// The proof-of-concept lookup (`bench`): the first adapter with that output ordinal.
    pub fn open(monitor: u32, longest: u32, fps: u32) -> Result<(Gpu, Pipeline), String> {
        // SAFETY: plain DXGI object creation; every out-pointer is a local that outlives its call and the
        // `windows` smart pointers release each COM object on drop.
        let (adapter, output) = unsafe {
            let factory: IDXGIFactory1 = CreateDXGIFactory1().map_err(|e| format!("DXGI factory: {e}"))?;
            let mut found = None;
            let mut index = 0;
            while let Ok(adapter) = factory.EnumAdapters1(index) {
                // The first adapter with outputs, like FFmpeg's ddagrab and the capture-only proof of concept.
                if let Ok(output) = adapter.EnumOutputs(monitor) {
                    found = Some((adapter, output));
                    break;
                }
                index += 1;
            }
            found.ok_or("that monitor was not found on any adapter")?
        };
        let gpu = Gpu::open_output(&adapter, &output)?;
        let pipeline = gpu.pipeline(longest, fps)?;
        Ok((gpu, pipeline))
    }

    /// Create a device on `adapter` and duplicate `output`. A refusal (secure desktop, another session, the output
    /// already duplicated) is an error; nothing else is ever tried.
    pub fn open_output(adapter: &IDXGIAdapter1, output: &IDXGIOutput) -> Result<Gpu, String> {
        // SAFETY: GetDesc/GetDesc1 fill a struct we own.
        let (coords, adapter_name) = unsafe {
            (
                output.GetDesc().map_err(|e| format!("output description: {e}"))?.DesktopCoordinates,
                utf16_name(&adapter.GetDesc1().map_err(|e| format!("adapter description: {e}"))?.Description),
            )
        };
        let source = ((coords.right - coords.left) as u32, (coords.bottom - coords.top) as u32);

        let mut device = None;
        let mut context = None;
        // SAFETY: out-pointers are locals; the adapter is a live COM pointer.
        unsafe {
            D3D11CreateDevice(
                adapter,
                D3D_DRIVER_TYPE_UNKNOWN,
                HMODULE::default(),
                D3D11_CREATE_DEVICE_BGRA_SUPPORT | D3D11_CREATE_DEVICE_VIDEO_SUPPORT,
                None,
                D3D11_SDK_VERSION,
                Some(&mut device),
                None,
                Some(&mut context),
            )
        }
        .map_err(|e| format!("Direct3D device: {e}"))?;
        let device: ID3D11Device = device.ok_or("no Direct3D device")?;
        let context: ID3D11DeviceContext = context.ok_or("no Direct3D context")?;
        // The encoder runs its own threads on this device, so it must serialize access to the immediate context.
        let multithread: ID3D10Multithread = device.cast().map_err(|e| format!("ID3D10Multithread: {e}"))?;
        // SAFETY: a simple flag call on a live COM object.
        unsafe {
            let _ = multithread.SetMultithreadProtected(true);
        }

        // SAFETY: the output and device are live; DuplicateOutput is refused (never worked around) on a secure desktop.
        let duplication = unsafe {
            output
                .cast::<IDXGIOutput1>()
                .map_err(|e| format!("IDXGIOutput1: {e}"))?
                .DuplicateOutput(&device)
                .map_err(|e| format!("DuplicateOutput refused: {e} (a secure desktop, another session, or the output is already duplicated); not capturing"))?
        };
        // The duplication must describe the monitor we resolved: the mode size is the output's desktop size.
        // SAFETY: GetDesc fills a struct we own.
        let mode = unsafe { duplication.GetDesc() }.ModeDesc;
        if (mode.Width, mode.Height) != source {
            return Err(format!("the duplicated output is {}x{}, the monitor is {}x{}", mode.Width, mode.Height, source.0, source.1));
        }

        let video_device: ID3D11VideoDevice = device.cast().map_err(|e| format!("video device: {e}"))?;
        let video_context: ID3D11VideoContext = context.cast().map_err(|e| format!("video context: {e}"))?;
        let mut query = None;
        // SAFETY: descriptor and out-pointer are locals.
        unsafe {
            device
                .CreateQuery(&D3D11_QUERY_DESC { Query: D3D11_QUERY_EVENT, MiscFlags: 0 }, Some(&mut query))
                .map_err(|e| format!("event query: {e}"))?;
        }
        let overlay = Overlay::new(&device, &context, &multithread, source);
        Ok(Gpu { device, context, duplication, video_device, video_context, query: query.ok_or("no event query")?, last: None, last_rtv: None, overlay, adapter_name, source })
    }

    /// The scaler and NV12 pool for a profile's size (BT.709, limited range out, full-range RGB in).
    pub fn pipeline(&self, longest: u32, fps: u32) -> Result<Pipeline, String> {
        let source = self.source;
        let target = scaled_size(source.0, source.1, longest);
        let content = D3D11_VIDEO_PROCESSOR_CONTENT_DESC {
            InputFrameFormat: D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE,
            InputFrameRate: DXGI_RATIONAL { Numerator: fps, Denominator: 1 },
            InputWidth: source.0,
            InputHeight: source.1,
            OutputFrameRate: DXGI_RATIONAL { Numerator: fps, Denominator: 1 },
            OutputWidth: target.0,
            OutputHeight: target.1,
            Usage: D3D11_VIDEO_USAGE_OPTIMAL_SPEED,
        };
        // SAFETY: `content` outlives the calls.
        let (enumerator, processor) = unsafe {
            let enumerator = self.video_device.CreateVideoProcessorEnumerator(&content).map_err(|e| format!("video processor enumerator: {e}"))?;
            let processor = self.video_device.CreateVideoProcessor(&enumerator, 0).map_err(|e| format!("video processor: {e}"))?;
            (enumerator, processor)
        };
        let src_rect = RECT { left: 0, top: 0, right: source.0 as i32, bottom: source.1 as i32 };
        let dst_rect = RECT { left: 0, top: 0, right: target.0 as i32, bottom: target.1 as i32 };
        let input_space = D3D11_VIDEO_PROCESSOR_COLOR_SPACE { _bitfield: color_space_bits(false, 0) };
        let output_space = D3D11_VIDEO_PROCESSOR_COLOR_SPACE { _bitfield: color_space_bits(true, 1) };
        // SAFETY: the rectangle and colour-space references outlive each call; the processor is live.
        unsafe {
            self.video_context.VideoProcessorSetStreamFrameFormat(&processor, 0, D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE);
            self.video_context.VideoProcessorSetStreamAutoProcessingMode(&processor, 0, false);
            self.video_context.VideoProcessorSetStreamSourceRect(&processor, 0, true, Some(&src_rect));
            self.video_context.VideoProcessorSetStreamDestRect(&processor, 0, true, Some(&dst_rect));
            self.video_context.VideoProcessorSetOutputTargetRect(&processor, true, Some(&dst_rect));
            self.video_context.VideoProcessorSetStreamColorSpace(&processor, 0, &input_space);
            self.video_context.VideoProcessorSetOutputColorSpace(&processor, &output_space);
        }

        let desc = D3D11_TEXTURE2D_DESC {
            Width: target.0,
            Height: target.1,
            MipLevels: 1,
            ArraySize: 1,
            Format: DXGI_FORMAT_NV12,
            SampleDesc: DXGI_SAMPLE_DESC { Count: 1, Quality: 0 },
            Usage: D3D11_USAGE_DEFAULT,
            BindFlags: D3D11_BIND_RENDER_TARGET.0 as u32,
            CPUAccessFlags: 0,
            MiscFlags: 0,
        };
        let view_desc = D3D11_VIDEO_PROCESSOR_OUTPUT_VIEW_DESC {
            ViewDimension: D3D11_VPOV_DIMENSION_TEXTURE2D,
            Anonymous: D3D11_VIDEO_PROCESSOR_OUTPUT_VIEW_DESC_0 { Texture2D: D3D11_TEX2D_VPOV { MipSlice: 0 } },
        };
        let mut pool = Vec::with_capacity(POOL);
        for _ in 0..POOL {
            let mut texture = None;
            let mut view = None;
            // SAFETY: descriptors and out-pointers are locals; the texture is created before its view.
            unsafe {
                self.device.CreateTexture2D(&desc, None, Some(&mut texture)).map_err(|e| format!("NV12 texture: {e}"))?;
                let texture: ID3D11Texture2D = texture.ok_or("no NV12 texture")?;
                self.video_device
                    .CreateVideoProcessorOutputView(&texture, &enumerator, &view_desc, Some(&mut view))
                    .map_err(|e| format!("NV12 output view: {e}"))?;
                pool.push((texture, view.ok_or("no NV12 view")?));
            }
        }
        Ok(Pipeline { enumerator, processor, pool, next: 0, target })
    }

    /// Keep a GPU copy of the picture just acquired (see `last`) and draw the mouse pointer onto the copy (the acquired
    /// texture is read-only and has no pointer). One GPU-side copy and one small draw; nothing reaches the CPU.
    pub fn keep(&mut self, frame: &ID3D11Texture2D) -> Result<(), String> {
        let mut desc = D3D11_TEXTURE2D_DESC::default();
        // SAFETY: GetDesc fills a struct we own.
        unsafe { frame.GetDesc(&mut desc) };
        let same_size = |t: &ID3D11Texture2D| {
            let mut d = D3D11_TEXTURE2D_DESC::default();
            // SAFETY: as above.
            unsafe { t.GetDesc(&mut d) };
            (d.Width, d.Height, d.Format) == (desc.Width, desc.Height, desc.Format)
        };
        if !self.last.as_ref().is_some_and(same_size) {
            // BindFlags are kept from the duplicated texture: the video processor accepts it as input, a copy with other flags is refused.
            desc.MiscFlags = 0;
            desc.CPUAccessFlags = 0;
            desc.Usage = D3D11_USAGE_DEFAULT;
            if self.overlay.can_draw() {
                desc.BindFlags |= D3D11_BIND_RENDER_TARGET.0 as u32; // the pointer is drawn onto this copy
            }
            let mut texture = None;
            // SAFETY: descriptor and out-pointer are locals.
            unsafe { self.device.CreateTexture2D(&desc, None, Some(&mut texture)) }.map_err(|e| format!("last-picture texture: {e}"))?;
            let texture: ID3D11Texture2D = texture.ok_or("no last-picture texture")?;
            self.last_rtv = None;
            if self.overlay.can_draw() {
                let mut view = None;
                // SAFETY: the texture was created above with the render-target bind flag; out-pointer is a local.
                unsafe { self.device.CreateRenderTargetView(&texture, None, Some(&mut view)) }.map_err(|e| format!("last-picture render target: {e}"))?;
                self.last_rtv = view;
            }
            self.last = Some(texture);
        }
        if let Some(last) = &self.last {
            // SAFETY: both textures are live, have the same size and format, and belong to this device.
            unsafe { self.context.CopyResource(last, frame) };
        }
        match &self.last_rtv {
            Some(rtv) => self.overlay.draw(rtv),
            None => Ok(()),
        }
    }

    /// Let Direct3D really destroy objects released since the last flush (it defers destruction of anything the
    /// context may still reference), so a replaced pool of textures does not pile up.
    pub fn flush(&self) {
        // SAFETY: ClearState/Flush on the live immediate context (the encoder's threads use it under the multithread lock).
        unsafe {
            self.context.ClearState();
            self.context.Flush();
        }
    }

    pub fn has_last(&self) -> bool {
        self.last.is_some()
    }

    /// Convert the retained last picture (after `keep`) with `pipe`.
    pub fn convert_last(&self, pipe: &mut Pipeline) -> Result<ID3D11Texture2D, String> {
        let last = self.last.as_ref().ok_or("no retained picture")?;
        self.convert(pipe, last, false)
    }

    /// Wait up to `timeout_ms` for the desktop to present a new frame.
    pub fn acquire(&mut self, timeout_ms: u32) -> Result<Acquired, String> {
        let mut info = DXGI_OUTDUPL_FRAME_INFO::default();
        let mut resource = None;
        // SAFETY: out-pointers are locals that outlive the call.
        let result = unsafe { self.duplication.AcquireNextFrame(timeout_ms, &mut info, &mut resource) };
        match result {
            Ok(()) => {}
            Err(e) if e.code() == DXGI_ERROR_WAIT_TIMEOUT => return Ok(Acquired::Timeout),
            Err(e) => return Err(format!("AcquireNextFrame: {e} (the screen mode changed, or a secure desktop took over); stopping")),
        }
        let texture: ID3D11Texture2D = resource.ok_or("no frame resource")?.cast().map_err(|e| format!("frame texture: {e}"))?;
        // The pointer arrives with the frame (position, shape); it must be read before the frame is released, also for a
        // frame that is then dropped as unchanged, because a shape is only reported once.
        self.overlay.update(&self.duplication, &info);
        Ok(Acquired::Frame(Frame { texture, info, pointer_dirty: self.overlay.dirty() }))
    }

    pub fn release(&self) {
        // SAFETY: releasing the frame acquired by `acquire`; an error here (no frame held) is harmless.
        unsafe {
            let _ = self.duplication.ReleaseFrame();
        }
    }

    /// GPU colour conversion BGRA -> NV12 into the next pool texture; returns it. With `wait_gpu` the call also waits
    /// for the GPU to finish (an event query), so that its duration is the true conversion time, not just the submit.
    pub fn convert(&self, pipe: &mut Pipeline, frame: &ID3D11Texture2D, wait_gpu: bool) -> Result<ID3D11Texture2D, String> {
        let input_desc = D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC {
            FourCC: 0,
            ViewDimension: D3D11_VPIV_DIMENSION_TEXTURE2D,
            Anonymous: D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC_0 { Texture2D: D3D11_TEX2D_VPIV { MipSlice: 0, ArraySlice: 0 } },
        };
        let mut input_view = None;
        // SAFETY: descriptor and out-pointer are locals; `frame` is the live duplicated texture.
        unsafe {
            self.video_device
                .CreateVideoProcessorInputView(frame, &pipe.enumerator, &input_desc, Some(&mut input_view))
                .map_err(|e| format!("input view: {e}"))?;
        }
        let input_view = input_view.ok_or("no input view")?;
        let (texture, out_view) = &pipe.pool[pipe.next];
        let stream = D3D11_VIDEO_PROCESSOR_STREAM {
            Enable: true.into(),
            OutputIndex: 0,
            InputFrameOrField: 0,
            PastFrames: 0,
            FutureFrames: 0,
            ppPastSurfaces: std::ptr::null_mut(),
            pInputSurface: ManuallyDrop::new(Some(input_view)),
            ppFutureSurfaces: std::ptr::null_mut(),
            ppPastSurfacesRight: std::ptr::null_mut(),
            pInputSurfaceRight: ManuallyDrop::new(None),
            ppFutureSurfacesRight: std::ptr::null_mut(),
        };
        // SAFETY: the stream array holds one fully initialised stream; the null past/future pointers match
        // PastFrames/FutureFrames = 0; the views are live for the duration of the call.
        let blt = unsafe { self.video_context.VideoProcessorBlt(&pipe.processor, out_view, 0, std::slice::from_ref(&stream)) };
        // Take the input view back out of its ManuallyDrop so it is released normally.
        drop(ManuallyDrop::into_inner(stream.pInputSurface));
        blt.map_err(|e| format!("VideoProcessorBlt: {e}"))?;
        if wait_gpu {
            // SAFETY: End/GetData on a query we own; GetData writes one 4-byte BOOL into the local `done` (TRUE = finished).
            unsafe {
                self.context.End(&self.query);
                self.context.Flush();
                let mut done = windows::core::BOOL(0);
                while !done.as_bool() {
                    let pointer = &mut done as *mut windows::core::BOOL as *mut core::ffi::c_void;
                    if self.context.GetData(&self.query, Some(pointer), 4, 0).is_err() {
                        return Err("event query failed".into());
                    }
                    std::thread::yield_now();
                }
            }
        }
        let texture = texture.clone();
        pipe.next = (pipe.next + 1) % POOL;
        Ok(texture)
    }
}
