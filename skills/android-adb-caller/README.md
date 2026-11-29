# Android caller

Run `scripts/make_call.py --devices` to inspect connectivity or `--list-contacts` to inspect configured names. Save contacts under `%LOCALAPPDATA%/OpenJarvisLocal/contacts.json`. Each entry can be a number string or an object with `number` and optional `aliases`. Weak fuzzy matches are suggestions. Sample numbers are blocked for dispatch. `--dry-run` only validates and discovers devices.
