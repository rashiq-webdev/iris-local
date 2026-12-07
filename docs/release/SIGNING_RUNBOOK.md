# Signing runbook (owner steps)

Nothing in this runbook has been done. No application was submitted, no secret or variable exists, and the workflow
has never run on GitHub. Steps marked (owner) need your accounts.

## A. Windows installer (SignPath Foundation)

1. **Fix the open blockers first** (see `SIGNPATH_APPLICATION.md`, section "Known gaps"): the installer's product
   name must match the SignPath project name, the project must be released in the form to be signed, and the
   download page must carry the "Code signing policy" text.
2. (owner) Enable multi-factor authentication on your GitHub account (the repository) and, later, on SignPath.
3. (owner) Publish `CODE_SIGNING_POLICY.md` text on the README and the website download page.
4. (owner) Apply at https://signpath.org/apply using the text in `SIGNPATH_APPLICATION.md`. Wait for the answer
   (acceptance is at SignPath's discretion; no timeline known).
5. (owner) After approval, in SignPath: create the organization and the project (slug of your choice), add the trusted
   build system "GitHub.com" and link it to the project, upload `.github/signpath/artifact-configuration.xml` as an
   artifact configuration (slug `initial`, or set the variable below), and create a signing policy (for example
   `release-signing`) that requires manual approval by you as approver and restricts origin to this repository.
   Create a CI user and its API token.
6. (owner) In GitHub: Settings > Secrets and variables > Actions.
   - Secret: `SIGNPATH_API_TOKEN`.
   - Variables: `SIGNPATH_ORGANIZATION_ID`, `SIGNPATH_PROJECT_SLUG`, `SIGNPATH_SIGNING_POLICY_SLUG`; optional
     `SIGNPATH_ARTIFACT_CONFIGURATION_SLUG` (default `initial`) and `SIGNPATH_EXPECTED_SIGNER_ORG` (default
     `SignPath Foundation`; adjust if the certificate subject differs).
   - Last: `SIGNPATH_ENABLED` = `true`. Until this exists the `sign` and `release` jobs are skipped.
7. Dry run first: Actions > release-windows > Run workflow on a branch. The `build` job uploads
   `installer-unsigned`. With `SIGNPATH_ENABLED` unset, nothing is signed or released.
8. First signed draft: push a version tag (`git tag v2.0.0-beta.1 && git push origin v2.0.0-beta.1`; your call, this
   lane pushed nothing). SignPath waits for your approval (e-mail / SignPath web page). The workflow verifies the
   signature, uploads `installer-signed` (installer + `SHA256SUMS.txt`) and creates a DRAFT release. It never publishes.
9. Verify on a clean Windows 11 VM (not the dev PC): download from the draft, `Get-AuthenticodeSignature` is Valid
   and names SignPath Foundation, `sha256sum -c SHA256SUMS.txt` (or `Get-FileHash`) matches, install, run, uninstall.
   Then publish the release by hand.
10. **SmartScreen:** a valid signature does not give instant reputation. With a SignPath Foundation (OV-style)
    certificate, Windows SmartScreen may still warn on new files until they build reputation. Say so in the release notes;
    do not promise "no warning".

### Known limits of this setup

- Only the NSIS installer is signed. The `iris-desktop.exe` inside it is not (SignPath cannot open an NSIS
  installer). Signing it too needs a two-stage build (sign the exe, then build the installer around it); not done.
- The Python server code is installed as source; the Python interpreter and packages are downloaded by the setup
  script on the user's PC and are not signed by this certificate.
- The workflow checks the signer organization string, not a certificate thumbprint. Pin the thumbprint after the
  first real signed build if you want a stricter check.

## B. Android (separate; own key, not SignPath)

The APK/AAB are signed with a key you own, read-only study of the current setup:

- `scripts/android_signing.py create` makes the key once at `Documents\Jarvis signing\jarvis-release.jks`
  (outside the repository; refuses to overwrite). The password is kept only in Windows Credential Manager
  (`local-jarvis/android-signing`) and shown with `scripts/show-signing-password.ps1`.
- `scripts/build-release.ps1` calls `android_signing.py env`, which writes the keystore path, alias and password to a
  temporary file; the script loads them into `JARVIS_KEYSTORE`, `JARVIS_KEY_ALIAS`, `JARVIS_KEYSTORE_PASSWORD` for the
  Gradle build only, deletes the file and clears the variables, then checks the APK with `apksigner verify`.
  `-Unsigned` skips the key. If there is no key the APK stays unsigned.
- **Back up the key file and the password now** (two places, for example an encrypted USB stick and a password
  manager). Losing either means installed phones can never update the app. Never commit the `.jks` or the password
  (the privacy scan flags keystores). Do not put the keystore in GitHub secrets for this workflow; the Android build
  is not part of `release-windows.yml`.
- Google Play enrolment, if you use it, can use Play App Signing; that is a separate decision and not set up.
