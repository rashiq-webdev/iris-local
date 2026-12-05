//! Draws the mouse pointer onto the GPU copy of the desktop (Desktop Duplication frames do not contain it).
//!
//! The duplicated desktop texture is read-only, so gpu.rs copies it into its own texture (`last`, it did already) and this
//! module draws the cursor onto that copy with a tiny shader pass: nothing is read back to the CPU. The cursor is a
//! small immutable BGRA texture uploaded when Windows reports a new shape (see pointer.rs for the shape conversion). Two
//! layers are drawn: the colour layer with ordinary alpha blending, then, only for shapes that invert the screen
//! (monochrome XOR, masked-colour XOR), a layer blended as `dst' = c * (1 - dst) + (1 - c) * dst` per channel, which for
//! c in {0, 1} is "invert this channel or leave it". The pointer is drawn at the desktop's size, before scaling, like
//! the Python path (ddagrab draw_mouse).
//!
//! The shader is compiled at run time with the system's d3dcompiler (a few lines of HLSL, once per capture). If that
//! fails the worker still streams, without a pointer (logged on stderr).

use std::ffi::c_void;

use windows::core::s;
use windows::Win32::Foundation::RECT;
use windows::Win32::Graphics::Direct3D::Fxc::D3DCompile;
use windows::Win32::Graphics::Direct3D::{ID3DBlob, D3D_PRIMITIVE_TOPOLOGY_TRIANGLESTRIP};
use windows::Win32::Graphics::Direct3D10::ID3D10Multithread;
use windows::Win32::Graphics::Direct3D11::*;
use windows::Win32::Graphics::Dxgi::Common::DXGI_FORMAT_B8G8R8A8_UNORM;
use windows::Win32::Graphics::Dxgi::*;

use crate::pointer::{placement, shape_to_pixels, Placement, MAX_SHAPE_BYTES};

const HLSL: &str = "Texture2D tex : register(t0);\n\
SamplerState smp : register(s0);\n\
struct V { float4 p : SV_Position; float2 uv : TEXCOORD0; };\n\
V vs(uint id : SV_VertexID) {\n\
  float2 uv = float2(id & 1, id >> 1);\n\
  V o; o.p = float4(uv.x * 2 - 1, 1 - uv.y * 2, 0, 1); o.uv = uv; return o;\n\
}\n\
float4 ps(V i) : SV_Target { return tex.Sample(smp, i.uv); }\n";

/// What the GPU needs of one cursor shape. The textures live as long as their views.
struct GpuShape {
    size: (u32, u32),
    color: ID3D11ShaderResourceView,
    invert: Option<ID3D11ShaderResourceView>,
}

/// The fixed pipeline objects for the two passes.
struct Draw {
    vs: ID3D11VertexShader,
    ps: ID3D11PixelShader,
    sampler: ID3D11SamplerState,
    blend_alpha: ID3D11BlendState,
    blend_invert: ID3D11BlendState,
    raster: ID3D11RasterizerState,
}

pub struct Overlay {
    device: ID3D11Device,
    context: ID3D11DeviceContext,
    multithread: ID3D10Multithread,
    draw: Option<Draw>,
    shape: Option<GpuShape>,
    /// Counts shapes received, so a changed cursor image is a change even when the position is the same.
    shape_id: u64,
    visible: bool,
    position: (i32, i32),
    /// What the last composite drew (position and shape), None for "no pointer drawn".
    drawn: Option<(i32, i32, u64)>,
    output: (u32, u32),
    buffer: Vec<u8>,
    shape_failed: bool,
}

fn compile(entry: windows::core::PCSTR, target: windows::core::PCSTR) -> Result<ID3DBlob, String> {
    let mut code: Option<ID3DBlob> = None;
    let mut errors: Option<ID3DBlob> = None;
    // SAFETY: the source pointer/length describe the static HLSL string; the entry and target are NUL-terminated literals;
    // both out-pointers are locals that outlive the call.
    let result = unsafe { D3DCompile(HLSL.as_ptr() as *const c_void, HLSL.len(), None, None, None, entry, target, 0, 0, &mut code, Some(&mut errors)) };
    if let Err(e) = result {
        let detail = errors
            .map(|blob| {
                // SAFETY: the blob owns GetBufferSize() readable bytes for as long as `blob` lives.
                let bytes = unsafe { std::slice::from_raw_parts(blob.GetBufferPointer() as *const u8, blob.GetBufferSize()) };
                String::from_utf8_lossy(bytes).trim().to_string()
            })
            .unwrap_or_default();
        return Err(format!("{e} {detail}"));
    }
    code.ok_or_else(|| "the shader compiler returned no code".to_string())
}

fn blob_bytes(blob: &ID3DBlob) -> &[u8] {
    // SAFETY: the blob owns GetBufferSize() readable bytes for as long as the borrow of `blob` lasts.
    unsafe { std::slice::from_raw_parts(blob.GetBufferPointer() as *const u8, blob.GetBufferSize()) }
}

fn build_draw(device: &ID3D11Device) -> Result<Draw, String> {
    let vs_code = compile(s!("vs"), s!("vs_4_0"))?;
    let ps_code = compile(s!("ps"), s!("ps_4_0"))?;
    let mut vs = None;
    let mut ps = None;
    let mut sampler = None;
    let mut blend_alpha = None;
    let mut blend_invert = None;
    let mut raster = None;

    let mut targets = [D3D11_RENDER_TARGET_BLEND_DESC::default(); 8];
    targets[0] = D3D11_RENDER_TARGET_BLEND_DESC {
        BlendEnable: true.into(),
        SrcBlend: D3D11_BLEND_SRC_ALPHA,
        DestBlend: D3D11_BLEND_INV_SRC_ALPHA,
        BlendOp: D3D11_BLEND_OP_ADD,
        SrcBlendAlpha: D3D11_BLEND_ZERO,
        DestBlendAlpha: D3D11_BLEND_ONE,
        BlendOpAlpha: D3D11_BLEND_OP_ADD,
        RenderTargetWriteMask: 0x7, // colour only, the alpha channel stays as it was
    };
    let alpha = D3D11_BLEND_DESC { AlphaToCoverageEnable: false.into(), IndependentBlendEnable: false.into(), RenderTarget: targets };
    targets[0].SrcBlend = D3D11_BLEND_INV_DEST_COLOR;
    targets[0].DestBlend = D3D11_BLEND_INV_SRC_COLOR;
    let invert = D3D11_BLEND_DESC { AlphaToCoverageEnable: false.into(), IndependentBlendEnable: false.into(), RenderTarget: targets };
    let sampler_desc = D3D11_SAMPLER_DESC {
        Filter: D3D11_FILTER_MIN_MAG_MIP_POINT,
        AddressU: D3D11_TEXTURE_ADDRESS_CLAMP,
        AddressV: D3D11_TEXTURE_ADDRESS_CLAMP,
        AddressW: D3D11_TEXTURE_ADDRESS_CLAMP,
        MipLODBias: 0.0,
        MaxAnisotropy: 1,
        ComparisonFunc: D3D11_COMPARISON_NEVER,
        BorderColor: [0.0; 4],
        MinLOD: 0.0,
        MaxLOD: f32::MAX,
    };
    let raster_desc = D3D11_RASTERIZER_DESC {
        FillMode: D3D11_FILL_SOLID,
        CullMode: D3D11_CULL_NONE,
        FrontCounterClockwise: false.into(),
        DepthBias: 0,
        DepthBiasClamp: 0.0,
        SlopeScaledDepthBias: 0.0,
        DepthClipEnable: true.into(),
        ScissorEnable: true.into(),
        MultisampleEnable: false.into(),
        AntialiasedLineEnable: false.into(),
    };
    // SAFETY: the bytecode slices are the compiler's output and outlive the calls; the descriptors and out-pointers are locals.
    unsafe {
        device.CreateVertexShader(blob_bytes(&vs_code), None, Some(&mut vs)).map_err(|e| format!("vertex shader: {e}"))?;
        device.CreatePixelShader(blob_bytes(&ps_code), None, Some(&mut ps)).map_err(|e| format!("pixel shader: {e}"))?;
        device.CreateSamplerState(&sampler_desc, Some(&mut sampler)).map_err(|e| format!("sampler: {e}"))?;
        device.CreateBlendState(&alpha, Some(&mut blend_alpha)).map_err(|e| format!("blend state: {e}"))?;
        device.CreateBlendState(&invert, Some(&mut blend_invert)).map_err(|e| format!("blend state: {e}"))?;
        device.CreateRasterizerState(&raster_desc, Some(&mut raster)).map_err(|e| format!("rasterizer state: {e}"))?;
    }
    Ok(Draw {
        vs: vs.ok_or("no vertex shader")?,
        ps: ps.ok_or("no pixel shader")?,
        sampler: sampler.ok_or("no sampler")?,
        blend_alpha: blend_alpha.ok_or("no blend state")?,
        blend_invert: blend_invert.ok_or("no blend state")?,
        raster: raster.ok_or("no rasterizer state")?,
    })
}

fn upload(device: &ID3D11Device, width: u32, height: u32, bgra: &[u8]) -> Result<ID3D11ShaderResourceView, String> {
    let desc = D3D11_TEXTURE2D_DESC {
        Width: width,
        Height: height,
        MipLevels: 1,
        ArraySize: 1,
        Format: DXGI_FORMAT_B8G8R8A8_UNORM,
        SampleDesc: windows::Win32::Graphics::Dxgi::Common::DXGI_SAMPLE_DESC { Count: 1, Quality: 0 },
        Usage: D3D11_USAGE_IMMUTABLE,
        BindFlags: D3D11_BIND_SHADER_RESOURCE.0 as u32,
        CPUAccessFlags: 0,
        MiscFlags: 0,
    };
    if bgra.len() != (width * height * 4) as usize {
        return Err("cursor pixel buffer has the wrong size".into());
    }
    let data = D3D11_SUBRESOURCE_DATA { pSysMem: bgra.as_ptr() as *const c_void, SysMemPitch: width * 4, SysMemSlicePitch: 0 };
    let mut texture = None;
    let mut view = None;
    // SAFETY: `data` points at `bgra`, which holds exactly width*height*4 bytes (checked above) and is copied by the call;
    // the descriptor and out-pointers are locals.
    unsafe {
        device.CreateTexture2D(&desc, Some(&data), Some(&mut texture)).map_err(|e| format!("cursor texture: {e}"))?;
        let texture: ID3D11Texture2D = texture.ok_or("no cursor texture")?;
        device.CreateShaderResourceView(&texture, None, Some(&mut view)).map_err(|e| format!("cursor view: {e}"))?;
    }
    view.ok_or_else(|| "no cursor view".to_string())
}

impl Overlay {
    pub fn new(device: &ID3D11Device, context: &ID3D11DeviceContext, multithread: &ID3D10Multithread, output: (u32, u32)) -> Overlay {
        let draw = match build_draw(device) {
            Ok(draw) => Some(draw),
            Err(e) => {
                eprintln!("the mouse pointer cannot be drawn (shader setup failed: {e}); streaming without it");
                None
            }
        };
        Overlay {
            device: device.clone(),
            context: context.clone(),
            multithread: multithread.clone(),
            draw,
            shape: None,
            shape_id: 0,
            visible: false,
            position: (0, 0),
            drawn: None,
            output,
            buffer: Vec::new(),
            shape_failed: false,
        }
    }

    pub fn can_draw(&self) -> bool {
        self.draw.is_some()
    }

    /// Take the pointer part of an acquired frame's info (call between AcquireNextFrame and ReleaseFrame).
    pub fn update(&mut self, duplication: &IDXGIOutputDuplication, info: &DXGI_OUTDUPL_FRAME_INFO) {
        if info.LastMouseUpdateTime != 0 {
            self.visible = info.PointerPosition.Visible.as_bool();
            self.position = (info.PointerPosition.Position.x, info.PointerPosition.Position.y);
        }
        let size = info.PointerShapeBufferSize as usize;
        if size != 0 {
            self.fetch_shape(duplication, size);
        }
    }

    fn fetch_shape(&mut self, duplication: &IDXGIOutputDuplication, size: usize) {
        self.shape_id += 1;
        self.shape = None;
        if self.draw.is_none() {
            return;
        }
        let result = self.load_shape(duplication, size);
        match result {
            Ok(shape) => {
                self.shape = Some(shape);
                self.shape_failed = false;
            }
            Err(e) => {
                if !self.shape_failed {
                    eprintln!("the mouse pointer shape cannot be used ({e}); the pointer is not drawn until it changes");
                }
                self.shape_failed = true;
            }
        }
    }

    fn load_shape(&mut self, duplication: &IDXGIOutputDuplication, size: usize) -> Result<GpuShape, String> {
        if size > MAX_SHAPE_BYTES {
            return Err(format!("{size} bytes is more than the {MAX_SHAPE_BYTES} accepted"));
        }
        self.buffer.clear();
        self.buffer.resize(size, 0);
        let mut required = 0u32;
        let mut info = DXGI_OUTDUPL_POINTER_SHAPE_INFO::default();
        // SAFETY: the buffer is `size` writable bytes and `size` is what we pass as its capacity; `required` and `info`
        // are locals. The call is made while the frame is held (between Acquire and Release), as the API requires.
        unsafe { duplication.GetFramePointerShape(size as u32, self.buffer.as_mut_ptr() as *mut c_void, &mut required, &mut info) }
            .map_err(|e| format!("GetFramePointerShape: {e}"))?;
        let image = shape_to_pixels(info.Type, info.Width, info.Height, info.Pitch, &self.buffer)?;
        let color = upload(&self.device, image.width, image.height, &image.color)?;
        let invert = match &image.invert {
            Some(pixels) => Some(upload(&self.device, image.width, image.height, pixels)?),
            None => None,
        };
        Ok(GpuShape { size: (image.width, image.height), color, invert })
    }

    fn wanted(&self) -> Option<(Placement, u64)> {
        if self.draw.is_none() {
            return None;
        }
        placement(self.visible, self.position, self.shape.as_ref().map(|s| s.size), self.output).map(|p| (p, self.shape_id))
    }

    /// Whether what would be drawn now differs from what the last composite drew (moved, shown, hidden, new shape,
    /// moved on or off the output). A still pointer, or one moving while hidden or off the output, is not a change.
    pub fn dirty(&self) -> bool {
        let now = self.wanted().map(|(p, id)| (p.x, p.y, id));
        now != self.drawn
    }

    /// Draw the pointer (if it is to be shown) onto `target`, a render target of the desktop's size, and remember what
    /// was drawn. Call right after the desktop has been copied into `target`.
    pub fn draw(&mut self, target: &ID3D11RenderTargetView) -> Result<(), String> {
        let wanted = self.wanted();
        self.drawn = wanted.map(|(p, id)| (p.x, p.y, id));
        let (Some((place, _)), Some(draw), Some(shape)) = (wanted, self.draw.as_ref(), self.shape.as_ref()) else {
            return Ok(());
        };
        let viewport = D3D11_VIEWPORT { TopLeftX: place.x as f32, TopLeftY: place.y as f32, Width: shape.size.0 as f32, Height: shape.size.1 as f32, MinDepth: 0.0, MaxDepth: 1.0 };
        let scissor = RECT { left: place.clipped.left, top: place.clipped.top, right: place.clipped.right, bottom: place.clipped.bottom };
        let context = &self.context;
        // The hardware encoder uses this immediate context from its own threads; hold the device's lock for the whole
        // sequence so our state is not changed between the calls.
        // SAFETY: Enter/Leave are paired below on every path; all objects passed are live COM objects of this device, the
        // viewport and scissor are locals that outlive the calls, and the state is reset (render target and shader
        // resource unbound) before Leave so the video processor never finds the target still bound.
        unsafe {
            self.multithread.Enter();
            context.OMSetRenderTargets(Some(&[Some(target.clone())]), None);
            context.RSSetViewports(Some(&[viewport]));
            context.RSSetScissorRects(Some(&[scissor]));
            context.RSSetState(&draw.raster);
            context.IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLESTRIP);
            context.VSSetShader(&draw.vs, None);
            context.PSSetShader(&draw.ps, None);
            context.PSSetSamplers(0, Some(&[Some(draw.sampler.clone())]));
            context.OMSetBlendState(&draw.blend_alpha, None, 0xffff_ffff);
            context.PSSetShaderResources(0, Some(&[Some(shape.color.clone())]));
            context.Draw(4, 0);
            if let Some(invert) = &shape.invert {
                context.OMSetBlendState(&draw.blend_invert, None, 0xffff_ffff);
                context.PSSetShaderResources(0, Some(&[Some(invert.clone())]));
                context.Draw(4, 0);
            }
            context.PSSetShaderResources(0, Some(&[None]));
            context.OMSetRenderTargets(None, None);
            self.multithread.Leave();
        }
        Ok(())
    }
}
