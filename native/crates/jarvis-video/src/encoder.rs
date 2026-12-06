//! Media Foundation hardware H.264 encoder fed with D3D11 textures (no CPU copy of raw frames).
//! Each `unsafe` block is one COM/MF call with the invariant noted beside it.

use std::mem::ManuallyDrop;

use crate::logic::encoder_output_span;

use windows::core::{Interface, GUID};
use windows::Win32::Graphics::Direct3D11::{ID3D11Device, ID3D11Texture2D};
use windows::Win32::Media::MediaFoundation::*;
use windows::Win32::System::Com::{CoCreateInstance, CoInitializeEx, CoTaskMemFree, CLSCTX_INPROC_SERVER, COINIT_MULTITHREADED};
use windows::Win32::System::Variant::VARIANT;

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum RateControl {
    Cbr,
    CappedVbr,
}

pub struct EncoderConfig {
    pub width: u32,
    pub height: u32,
    pub fps: u32,
    /// Mean bits per second (MF_MT_AVG_BITRATE, MeanBitRate).
    pub bitrate: u32,
    /// Peak bits per second in capped VBR (MaxBitRate).
    pub max_bitrate: u32,
    pub rate_control: RateControl,
}

pub struct Encoder {
    transform: IMFTransform,
    /// Set only when `transform` came from IMFActivate::ActivateObject: its ShutdownObject releases what the activation holds.
    activate: Option<IMFActivate>,
    events: Option<IMFMediaEventGenerator>,
    codec: Option<ICodecAPI>,
    /// Kept alive for as long as the transform uses it.
    _manager: IMFDXGIDeviceManager,
    pub name: String,
    pub hardware: bool,
    pub asynchronous: bool,
    pub settings: Vec<String>,
    credits: u32,
    output_sample: Option<IMFSample>,
    renegotiated: bool,
}

pub fn startup() -> Result<(), String> {
    // SAFETY: process-wide COM/Media Foundation initialisation, called once from main before any other use.
    unsafe {
        CoInitializeEx(None, COINIT_MULTITHREADED).ok().map_err(|e| format!("COM init: {e}"))?;
        MFStartup(MF_VERSION, MFSTARTUP_FULL).map_err(|e| format!("MFStartup: {e}"))?;
    }
    Ok(())
}

fn pack(hi: u32, lo: u32) -> u64 {
    ((hi as u64) << 32) | lo as u64
}

fn media_type(subtype: &GUID, config: &EncoderConfig, output: bool) -> Result<IMFMediaType, String> {
    // SAFETY: attribute setters on a media type we just created; GUID/value references outlive each call.
    unsafe {
        let t = MFCreateMediaType().map_err(|e| format!("media type: {e}"))?;
        let e = |what: &'static str| move |err: windows::core::Error| format!("media type {what}: {err}");
        t.SetGUID(&MF_MT_MAJOR_TYPE, &MFMediaType_Video).map_err(e("major"))?;
        t.SetGUID(&MF_MT_SUBTYPE, subtype).map_err(e("subtype"))?;
        t.SetUINT64(&MF_MT_FRAME_SIZE, pack(config.width, config.height)).map_err(e("size"))?;
        t.SetUINT64(&MF_MT_FRAME_RATE, pack(config.fps, 1)).map_err(e("rate"))?;
        t.SetUINT64(&MF_MT_PIXEL_ASPECT_RATIO, pack(1, 1)).map_err(e("aspect"))?;
        t.SetUINT32(&MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive.0 as u32).map_err(e("interlace"))?;
        if output {
            t.SetUINT32(&MF_MT_AVG_BITRATE, config.bitrate).map_err(e("bitrate"))?;
            t.SetUINT32(&MF_MT_MPEG2_PROFILE, eAVEncH264VProfile_High.0 as u32).map_err(e("profile"))?;
        }
        // BT.709, limited range: what the GPU converter writes.
        t.SetUINT32(&MF_MT_VIDEO_NOMINAL_RANGE, MFNominalRange_16_235.0 as u32).map_err(e("range"))?;
        t.SetUINT32(&MF_MT_YUV_MATRIX, MFVideoTransferMatrix_BT709.0 as u32).map_err(e("matrix"))?;
        t.SetUINT32(&MF_MT_VIDEO_PRIMARIES, MFVideoPrimaries_BT709.0 as u32).map_err(e("primaries"))?;
        t.SetUINT32(&MF_MT_TRANSFER_FUNCTION, MFVideoTransFunc_709.0 as u32).map_err(e("transfer"))?;
        Ok(t)
    }
}

impl Encoder {
    /// Try each hardware H.264 encoder MFT in the system's preferred order until one accepts this device and format.
    pub fn open(device: &ID3D11Device, config: &EncoderConfig, log: &mut Vec<String>) -> Result<Encoder, String> {
        // SAFETY: MFCreateDXGIDeviceManager gives a manager we own; ResetDevice binds the live device to it.
        let (manager, _token) = unsafe {
            let mut token = 0u32;
            let mut manager = None;
            MFCreateDXGIDeviceManager(&mut token, &mut manager).map_err(|e| format!("device manager: {e}"))?;
            let manager: IMFDXGIDeviceManager = manager.ok_or("no device manager")?;
            manager.ResetDevice(device, token).map_err(|e| format!("device manager reset: {e}"))?;
            (manager, token)
        };
        let input = MFT_REGISTER_TYPE_INFO { guidMajorType: MFMediaType_Video, guidSubtype: MFVideoFormat_NV12 };
        let output = MFT_REGISTER_TYPE_INFO { guidMajorType: MFMediaType_Video, guidSubtype: MFVideoFormat_H264 };
        let mut activates: *mut Option<IMFActivate> = std::ptr::null_mut();
        let mut count = 0u32;
        // SAFETY: MFTEnumEx allocates an array of `count` activation objects with CoTaskMemAlloc; we move each out
        // exactly once into owned smart pointers and free the array itself once.
        let candidates: Vec<IMFActivate> = unsafe {
            MFTEnumEx(
                MFT_CATEGORY_VIDEO_ENCODER,
                MFT_ENUM_FLAG_HARDWARE | MFT_ENUM_FLAG_SORTANDFILTER,
                Some(&input),
                Some(&output),
                &mut activates,
                &mut count,
            )
            .map_err(|e| format!("MFTEnumEx: {e}"))?;
            let mut list = Vec::new();
            for i in 0..count as usize {
                if let Some(a) = (*activates.add(i)).take() {
                    list.push(a);
                }
            }
            CoTaskMemFree(Some(activates as *const _));
            list
        };
        if candidates.is_empty() {
            return Err("no hardware H.264 encoder MFT is registered for NV12 input on this machine".into());
        }
        let mut last = String::new();
        for activate in candidates {
            let name = friendly_name(&activate);
            match Self::try_candidate(&activate, &manager, config, name.clone()) {
                Ok(encoder) => return Ok(encoder),
                Err(e) => {
                    log.push(format!("{name}: {e}"));
                    last = format!("{name}: {e}");
                }
            }
        }
        Err(format!("no hardware H.264 MFT accepted the Direct3D device and format; last error: {last}"))
    }

    fn try_candidate(activate: &IMFActivate, manager: &IMFDXGIDeviceManager, config: &EncoderConfig, name: String) -> Result<Encoder, String> {
        // SAFETY: activation creates the MFT; every later call is a COM method on live objects owned here.
        // Create the MFT from its CLSID, not with ActivateObject: on this machine every ActivateObject left three kernel handles
        // (an event, a registry key and a wait registration) and memory behind for the life of the process, however it was shut
        // down, so each profile change grew the worker. CoCreateInstance of the same MFT leaves nothing behind (measured:
        // docs/performance/ROBUSTNESS.md). ActivateObject stays as the fallback for an MFT that has no creatable CLSID.
        // SAFETY: GetGUID reads one attribute; CoCreateInstance makes an in-process MFT that we own and release.
        let direct: Option<IMFTransform> = unsafe {
            activate
                .GetGUID(&MFT_TRANSFORM_CLSID_Attribute)
                .ok()
                .and_then(|clsid| CoCreateInstance::<_, IMFTransform>(&clsid, None, CLSCTX_INPROC_SERVER).ok())
        };
        let (transform, activated): (IMFTransform, Option<IMFActivate>) = match direct {
            Some(transform) => (transform, None),
            None => (unsafe { activate.ActivateObject() }.map_err(|e| format!("activate: {e}"))?, Some(activate.clone())),
        };
        let mut settings = Vec::new();
        // SAFETY: attribute reads/writes on the transform's own attribute store.
        let asynchronous = unsafe {
            let attributes = transform.GetAttributes().map_err(|e| format!("attributes: {e}"))?;
            let asynchronous = attributes.GetUINT32(&MF_TRANSFORM_ASYNC).unwrap_or(0) != 0;
            if asynchronous {
                attributes.SetUINT32(&MF_TRANSFORM_ASYNC_UNLOCK, 1).map_err(|e| format!("async unlock: {e}"))?;
            }
            let _ = attributes.SetUINT32(&MF_LOW_LATENCY, 1);
            asynchronous
        };
        // SAFETY: the manager pointer is passed as an integer parameter as the API requires and stays alive in `Encoder`.
        unsafe {
            transform
                .ProcessMessage(MFT_MESSAGE_SET_D3D_MANAGER, manager.as_raw() as usize)
                .map_err(|e| format!("MFT_MESSAGE_SET_D3D_MANAGER: {e}"))?;
        }
        let codec: Option<ICodecAPI> = transform.cast().ok();
        if let Some(codec) = &codec {
            let rc = match config.rate_control {
                RateControl::Cbr => 0u32,       // eAVEncCommonRateControlMode_CBR
                RateControl::CappedVbr => 2u32, // eAVEncCommonRateControlMode_PeakConstrainedVBR
            };
            let set = |settings: &mut Vec<String>, label: &str, key: &GUID, value: u32| {
                // SAFETY: SetValue reads the VARIANT for the duration of the call.
                let result = unsafe { codec.SetValue(key, &VARIANT::from(value)) };
                settings.push(match result {
                    Ok(()) => format!("{label}={value}: ok"),
                    Err(e) => format!("{label}={value}: refused ({e})"),
                });
            };
            set(&mut settings, "RateControlMode", &CODECAPI_AVEncCommonRateControlMode, rc);
            set(&mut settings, "MeanBitRate", &CODECAPI_AVEncCommonMeanBitRate, config.bitrate);
            if config.rate_control == RateControl::CappedVbr {
                set(&mut settings, "MaxBitRate", &CODECAPI_AVEncCommonMaxBitRate, config.max_bitrate);
            }
            set(&mut settings, "LowLatency", &CODECAPI_AVEncCommonLowLatency, 1);
            set(&mut settings, "BPictureCount", &CODECAPI_AVEncMPVDefaultBPictureCount, 0);
            set(&mut settings, "RealTime", &CODECAPI_AVEncCommonRealTime, 1);
            {
                // SAFETY: SetValue reads the VARIANT (a VT_BOOL) for the duration of the call.
                let result = unsafe { codec.SetValue(&CODECAPI_AVLowLatencyMode, &VARIANT::from(true)) };
                settings.push(match result {
                    Ok(()) => "AVLowLatencyMode=true: ok".to_string(),
                    Err(e) => format!("AVLowLatencyMode=true: refused ({e})"),
                });
            }
            set(&mut settings, "QualityVsSpeed", &CODECAPI_AVEncCommonQualityVsSpeed, 0);
            set(&mut settings, "GOPSize", &CODECAPI_AVEncMPVGOPSize, 100_000);
        } else {
            settings.push("ICodecAPI: not exposed by this MFT".into());
        }
        let out_type = media_type(&MFVideoFormat_H264, config, true)?;
        let in_type = media_type(&MFVideoFormat_NV12, config, false)?;
        // SAFETY: media types are live; encoders require the output type before the input type.
        unsafe {
            transform.SetOutputType(0, &out_type, 0).map_err(|e| format!("SetOutputType(H264): {e}"))?;
            transform.SetInputType(0, &in_type, 0).map_err(|e| format!("SetInputType(NV12): {e}"))?;
        }
        // SAFETY: stream messages and a stream-info query on the configured MFT.
        let (output_size, provides) = unsafe {
            let info = transform.GetOutputStreamInfo(0).map_err(|e| format!("output stream info: {e}"))?;
            transform.ProcessMessage(MFT_MESSAGE_NOTIFY_BEGIN_STREAMING, 0).map_err(|e| format!("begin streaming: {e}"))?;
            transform.ProcessMessage(MFT_MESSAGE_NOTIFY_START_OF_STREAM, 0).map_err(|e| format!("start of stream: {e}"))?;
            (info.cbSize, info.dwFlags & MFT_OUTPUT_STREAM_PROVIDES_SAMPLES.0 as u32 != 0)
        };
        let output_sample = if provides {
            None
        } else {
            // SAFETY: creating a memory-backed output sample of the size the MFT asked for (with headroom for key frames).
            Some(unsafe {
                let sample = MFCreateSample().map_err(|e| format!("output sample: {e}"))?;
                let buffer = MFCreateMemoryBuffer(output_size.max(1 << 20)).map_err(|e| format!("output buffer: {e}"))?;
                sample.AddBuffer(&buffer).map_err(|e| format!("output buffer add: {e}"))?;
                sample
            })
        };
        let events = if asynchronous { transform.cast::<IMFMediaEventGenerator>().ok() } else { None };
        // Hardware yes/no is the MFT_ENUM_FLAG_HARDWARE filter used in `open`: an MFT that got here was enumerated as hardware.
        Ok(Encoder {
            transform,
            activate: activated,
            events,
            codec,
            _manager: manager.clone(),
            name,
            hardware: true,
            asynchronous,
            settings,
            credits: 0,
            output_sample,
            renegotiated: false,
        })
    }

    /// Ask for a keyframe (IDR) on the next submitted frame. Returns whether the encoder accepted the request.
    pub fn force_key(&self) -> bool {
        match &self.codec {
            // SAFETY: SetValue reads the VARIANT for the duration of the call.
            Some(codec) => unsafe { codec.SetValue(&CODECAPI_AVEncVideoForceKeyFrame, &VARIANT::from(1u32)).is_ok() },
            None => false,
        }
    }

    fn next_event(&self) -> Result<u32, String> {
        let events = self.events.as_ref().ok_or("no event generator")?;
        // SAFETY: blocking event fetch on a live generator; the run has a watchdog in main.
        unsafe {
            let event = events.GetEvent(MEDIA_EVENT_GENERATOR_GET_EVENT_FLAGS(0)).map_err(|e| format!("GetEvent: {e}"))?;
            event.GetType().map_err(|e| format!("event type: {e}"))
        }
    }

    /// Hand one NV12 texture to the encoder (waits for the MFT to ask for input first).
    pub fn submit(&mut self, texture: &ID3D11Texture2D, pts_100ns: i64, duration_100ns: i64) -> Result<(), String> {
        // SAFETY: wraps the texture (subresource 0) in a Media Foundation buffer; the texture outlives the sample
        // because the sample holds a COM reference to it.
        let sample = unsafe {
            let buffer = MFCreateDXGISurfaceBuffer(&ID3D11Texture2D::IID, texture, 0, false).map_err(|e| format!("surface buffer: {e}"))?;
            if let Ok(plane) = buffer.cast::<IMF2DBuffer>() {
                if let Ok(length) = plane.GetContiguousLength() {
                    let _ = buffer.SetCurrentLength(length);
                }
            }
            let sample = MFCreateSample().map_err(|e| format!("sample: {e}"))?;
            sample.AddBuffer(&buffer).map_err(|e| format!("sample buffer: {e}"))?;
            sample.SetSampleTime(pts_100ns).map_err(|e| format!("sample time: {e}"))?;
            sample.SetSampleDuration(duration_100ns).map_err(|e| format!("sample duration: {e}"))?;
            sample
        };
        while self.asynchronous && self.credits == 0 {
            match self.next_event()? {
                t if t == METransformNeedInput.0 as u32 => self.credits += 1,
                t if t == METransformHaveOutput.0 as u32 => return Err("encoder produced output before input was submitted".into()),
                _ => {}
            }
        }
        // SAFETY: the sample is fully initialised and live for the call.
        unsafe { self.transform.ProcessInput(0, &sample, 0) }.map_err(|e| format!("ProcessInput: {e}"))?;
        self.credits = self.credits.saturating_sub(1);
        Ok(())
    }

    /// Wait for the compressed frame belonging to the last submitted texture and append its Annex B bytes to `out`.
    pub fn receive(&mut self, out: &mut Vec<u8>) -> Result<(), String> {
        loop {
            if self.asynchronous {
                match self.next_event()? {
                    t if t == METransformHaveOutput.0 as u32 => {}
                    t if t == METransformNeedInput.0 as u32 => {
                        self.credits += 1;
                        continue;
                    }
                    _ => continue,
                }
            }
            if self.pull(out)? {
                return Ok(());
            }
        }
    }

    /// One ProcessOutput. Ok(false) when the MFT only renegotiated its stream (no data yet).
    fn pull(&mut self, out: &mut Vec<u8>) -> Result<bool, String> {
        let mut data = MFT_OUTPUT_DATA_BUFFER {
            dwStreamID: 0,
            pSample: ManuallyDrop::new(self.output_sample.clone()),
            pEvents: ManuallyDrop::new(None),
            dwStatus: 0,
        };
        let mut status = 0u32;
        // SAFETY: one initialised output buffer record; the pointers inside refer to live COM objects.
        let result = unsafe { self.transform.ProcessOutput(0, std::slice::from_mut(&mut data), &mut status) };
        let sample = ManuallyDrop::into_inner(std::mem::replace(&mut data.pSample, ManuallyDrop::new(None)));
        drop(ManuallyDrop::into_inner(std::mem::replace(&mut data.pEvents, ManuallyDrop::new(None))));
        if let Err(e) = &result {
            if e.code() == MF_E_TRANSFORM_STREAM_CHANGE && !self.renegotiated {
                // The MFT announces its final output type (with the SPS/PPS sequence header) after the first frame.
                self.renegotiated = true;
                // SAFETY: take the first output type the MFT offers and set it, as the stream-change protocol requires.
                unsafe {
                    let offered = self.transform.GetOutputAvailableType(0, 0).map_err(|e| format!("renegotiate: output type: {e}"))?;
                    self.transform.SetOutputType(0, &offered, 0).map_err(|e| format!("renegotiate: SetOutputType: {e}"))?;
                }
                return Ok(false);
            }
        }
        result.map_err(|e| format!("ProcessOutput: {e}"))?;
        let sample = sample.ok_or("encoder returned no sample")?;
        // SAFETY: Lock/Unlock pair on a contiguous buffer; the slice is copied before Unlock.
        unsafe {
            let buffer = sample.ConvertToContiguousBuffer().map_err(|e| format!("output buffer: {e}"))?;
            let mut pointer = std::ptr::null_mut();
            let mut length = 0u32;
            buffer.Lock(&mut pointer, None, Some(&mut length)).map_err(|e| format!("output lock: {e}"))?;
            // Null and size are checked before anything is copied; every exit after a successful Lock unlocks first.
            let span = encoder_output_span(pointer.is_null(), length, out.len());
            if let Ok(count) = span {
                if count > 0 {
                    out.extend_from_slice(std::slice::from_raw_parts(pointer, count));
                }
            }
            buffer.Unlock().map_err(|e| format!("output unlock: {e}"))?;
            span?;
            if self.output_sample.is_some() {
                let _ = buffer.SetCurrentLength(0);
            }
        }
        Ok(true)
    }
}

impl Drop for Encoder {
    fn drop(&mut self) {
        // SAFETY: stream messages to a live MFT; errors are ignored because the object is being released anyway. Ending
        // the stream before release lets the hardware MFT free its session promptly when a profile change replaces it.
        unsafe {
            let _ = self.transform.ProcessMessage(MFT_MESSAGE_COMMAND_FLUSH, 0);
            let _ = self.transform.ProcessMessage(MFT_MESSAGE_NOTIFY_END_OF_STREAM, 0);
            let _ = self.transform.ProcessMessage(MFT_MESSAGE_NOTIFY_END_STREAMING, 0);
            let _ = self.transform.ProcessMessage(MFT_MESSAGE_SET_D3D_MANAGER, 0); // let go of the device manager
            if let Ok(shutdown) = self.transform.cast::<IMFShutdown>() {
                let _ = shutdown.Shutdown(); // media sources and some MFTs free their sessions only on Shutdown
            }
            // The activation object owns the MFT it created: without ShutdownObject the MFT (and what a hardware encoder
            // keeps per instance) stays alive after every profile change.
            if let Some(activate) = &self.activate {
                let _ = activate.ShutdownObject();
            }
        }
    }
}

/// Names of the registered hardware H.264 encoder MFTs and whether each one activates (no device bound): a diagnostic.
pub fn list_hardware_encoders() -> Result<Vec<String>, String> {
    let input = MFT_REGISTER_TYPE_INFO { guidMajorType: MFMediaType_Video, guidSubtype: MFVideoFormat_NV12 };
    let output = MFT_REGISTER_TYPE_INFO { guidMajorType: MFMediaType_Video, guidSubtype: MFVideoFormat_H264 };
    let mut activates: *mut Option<IMFActivate> = std::ptr::null_mut();
    let mut count = 0u32;
    // SAFETY: same ownership rules as in `Encoder::open`: the array is freed once, each element moved out once.
    let found: Vec<IMFActivate> = unsafe {
        MFTEnumEx(MFT_CATEGORY_VIDEO_ENCODER, MFT_ENUM_FLAG_HARDWARE | MFT_ENUM_FLAG_SORTANDFILTER, Some(&input), Some(&output), &mut activates, &mut count)
            .map_err(|e| format!("MFTEnumEx: {e}"))?;
        let mut list = Vec::new();
        for i in 0..count as usize {
            if let Some(a) = (*activates.add(i)).take() {
                list.push(a);
            }
        }
        CoTaskMemFree(Some(activates as *const _));
        list
    };
    Ok(found
        .iter()
        .map(|a| {
            // SAFETY: creating (and immediately dropping) the MFT object.
            let activated: Result<IMFTransform, _> = unsafe { a.ActivateObject() };
            format!("{}: {}", friendly_name(a), match activated { Ok(_) => "activates".to_string(), Err(e) => format!("ActivateObject failed ({e})") })
        })
        .collect())
}

fn friendly_name(activate: &IMFActivate) -> String {
    let mut buffer = [0u16; 256];
    let mut length = 0u32;
    // SAFETY: GetString fills the buffer we own and reports the length written.
    match unsafe { activate.GetString(&MFT_FRIENDLY_NAME_Attribute, &mut buffer, Some(&mut length)) } {
        Ok(()) => String::from_utf16_lossy(&buffer[..(length as usize).min(buffer.len())]),
        Err(_) => "unnamed hardware encoder".into(),
    }
}
