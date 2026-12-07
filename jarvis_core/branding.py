"""The one place for the product's user-facing names (IRIS program P1a).

The name is NOT final and not legally cleared (docs/branding/NAME_AVAILABILITY.md). Everything a person reads
(window and notification titles, About, headers) takes its name from here, so a rename is a change to this file, to
`desktop/src/branding.ts`, to `desktop/src-tauri/src/branding.rs` and to `android/.../Branding.kt` +
`res/values/branding.xml`, and nothing else.

Two names, deliberately separate: ASSISTANT_NAME ("Iris") is what people see and hear day to day (window titles,
headers, notifications, onboarding, help); PRODUCT_NAME ("IRIS Local") is the formal name, for About, installer text,
store, repository and website titles only.

Prompts, spoken lines and server messages take the name from here (P2a; the HUD page through @@ASSISTANT@@ placeholders
filled in by jarvis_server/pages.py; scripts that run outside the project folder carry the literal). The wake phrase stays "Hey Jarvis": no "Hey Iris"
model exists, and the product name does not change what the wake word model hears.

`COMPAT` is the explicit "never rename" block: internal identifiers that installed copies, paired phones, signed
updates and saved user data depend on. It is documentation plus the reference for `tests/test_branding_guard.py`;
no code reads it, so editing it changes nothing at runtime (the guard test compares it with the real files).
"""

PRODUCT_NAME = "IRIS Local"
ASSISTANT_NAME = "Iris"
LEGACY_NAME = "Jarvis"
# The name in Tamil script, for Tamil replies and sample phrases. UNREVIEWED by a native speaker (docs/branding/TAMIL_NAME_REVIEW.md).
# The Tamil voice (MMS) cannot read Latin letters, so the Tamil spelling is what gets pronounced; speech.TAMIL_LOANWORDS maps
# the English word to it. LEGACY is kept because the wake phrase and the Tamil wake regexes still hear it.
ASSISTANT_NAME_TAMIL = "ஐரிஸ்"
LEGACY_NAME_TAMIL = "ஜார்விஸ்"
TAGLINE = "Your devices. Your intelligence. Your control."
TAGLINE_ALT = "Personal intelligence, beautifully connected."
WAKE_PHRASE = "Hey Jarvis"          # the phrase the wake word models were trained on; not the product name
DESKTOP_APP_NAME = f"{ASSISTANT_NAME} Desktop"
MOBILE_APP_NAME = f"{ASSISTANT_NAME} Mobile for Android"
LIVE_NAME = f"{ASSISTANT_NAME} Live"
SETUP_NAME = f"{ASSISTANT_NAME} Setup"    # the onboarding (Easy / Standard / Advanced)
HELP_NAME = f"{ASSISTANT_NAME} Help"

COMPAT = {
    "android_application_id": "com.jarvis.local",
    "android_namespace": "com.jarvis.local",
    "tauri_product_name": "Iris",
    "tauri_identifier": "local.jarvis.desktop",
    "data_dir_name": "OpenJarvisLocal",
    "credential_prefix": "iris/",
    "legacy_credential_prefix": "local-jarvis/",
    "python_distribution": "local-jarvis",
    "scheduled_task": "Jarvis-Server",
    "deep_link_scheme": "jarvis-connect",
    "env_vars": ("JARVIS_DIR", "JARVIS_URL", "JARVIS_VERSION", "JARVIS_ANDROID_BUILD_DIR", "JARVIS_STAGE_NATIVE",
                 "JARVIS_SIGNING_ENV_FILE", "JARVIS_KEYSTORE", "JARVIS_KEY_ALIAS", "JARVIS_KEYSTORE_PASSWORD",
                 "JARVIS_SIGNING_PASSWORD"),
    "rust_crates": ("jarvis-desktop", "jarvis-audio", "jarvis-capture", "jarvis-common", "jarvis-gpu-probe",
                    "jarvis-video"),
}
