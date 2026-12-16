# Third-party notices

The APK bundles the Chameleon Unleashed web app and its published CDN resources. They are
distributed here under the terms of their own licences:

- Chameleon Unleashed firmware and web app, https://github.com/SecLabz/ChameleonUnleashed,
  GPL-3.0-or-later. `LICENSE` beside this file is its licence.
- ChameleonUltra, https://github.com/RfidResearchGroup/ChameleonUltra, GPL-3.0-or-later,
  the hardware and firmware lineage this fork builds on.
- The NFC WASM engine, the Hardnested engine and the MIFARE dictionaries from
  https://github.com/SecLabz/nfc-libs-rs, GPL-3.0-or-later. Their `LICENSE` and
  `docs/licenses/NOTICE.md` ship inside every packaged CDN resource under `core/`,
  `hardnested/` and `tables/`.
- The MIFARE dictionary notices in `docs/licenses/mifare-dictionaries.txt` inside those same
  resource directories.
- fflate 0.8.2, MIT, Copyright (c) 2023 Arjun Barrett (`fflate.LICENSE.txt` in the web bundle).

The app itself contains no third-party Java code: it uses framework APIs only.

"Chameleon Ultra" names the hardware this app talks to. This app is not published by
RfidResearchGroup or SecLabz.

## Future sources

- ChameleonUltraGUI, https://github.com/GameTec-live/ChameleonUltraGUI, GPL-3.0. Features taken
  from it are re-implemented in the web app; vendored files or tables keep their notice here. Same
  licence family as this repository, so a combined work is fine.

