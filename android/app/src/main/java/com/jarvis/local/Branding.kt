package com.jarvis.local

/**
 * The one place for the phone app's user-facing names (IRIS program P1a). The name is NOT final and not legally
 * cleared (docs/branding/NAME_AVAILABILITY.md): change it here, in `res/values/branding.xml` (the manifest labels;
 * BrandingTest keeps the two in step), `jarvis_core/branding.py` and `desktop/src/branding.ts`, and nowhere else.
 *
 * Two names, deliberately separate: [ASSISTANT] ("Iris") is what people see and hear day to day (headers,
 * notifications, onboarding, help); [PRODUCT] ("IRIS Local") is the formal name, for About, store, repository and
 * website titles only. Prompts and spoken text are not routed here yet (P2a). The wake phrase stays "Hey Jarvis":
 * no "Hey Iris" model exists.
 */
object Branding {
    const val PRODUCT = "IRIS Local"
    const val ASSISTANT = "Iris"
    const val LEGACY_NAME = "Jarvis"
    const val TAGLINE = "Your devices. Your intelligence. Your control."
    const val TAGLINE_ALT = "Personal intelligence, beautifully connected."
    const val WAKE_PHRASE = "Hey Jarvis"          // what the wake word models were trained on; not the product name
    const val DESKTOP_APP = "$ASSISTANT Desktop"
    const val MOBILE_APP = "$ASSISTANT Mobile for Android"
    const val LIVE = "$ASSISTANT Live"
    const val SETUP = "$ASSISTANT Setup"           // the onboarding (Easy / Standard / Advanced)
    const val HELP = "$ASSISTANT Help"

    /**
     * Internal identifiers that must never follow the display name: installed copies, paired devices, signed updates
     * and saved data depend on them. Documentation plus the reference for BrandingTest; nothing reads it at runtime.
     */
    object Compat {
        const val APPLICATION_ID = "com.jarvis.local"
        const val DEEP_LINK_SCHEME = "jarvis-connect"
        const val KEYSTORE_IDENTITY_ALIAS = "jarvis-connect-identity"
        const val KEYSTORE_BRAIN_ALIAS = "jarvis-brain-key"
        const val DEVICE_HEADER = "X-Jarvis-Device"
        const val SIGNATURE_HEADER = "X-Jarvis-Sig"
    }
}
