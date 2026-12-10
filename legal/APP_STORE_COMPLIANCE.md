# Kronos: App Store compliance checklist

Reviewed 2026-11-27 by Claude Code against the code in this repository. Re-check whenever a feature, permission, SDK or outside service changes.

**Distribution:** Personal research tool; the Apple app connects to the owner's private server.

## To do before the first public submission

- [ ] Fill the placeholders Aaron Watson, jawlesseel@gmail.com and the State of Texas, United States in every file in `legal/`.
- [ ] Publish `PRIVACY.md` (and `TERMS.md`) at a public URL and enter it as the Privacy Policy URL in App Store Connect. Every app needs one, even if it collects nothing.
- [ ] Add an in-app link to the privacy policy and terms, for example Settings > About (Guideline 5.1.1(i)). Show the third-party notices there too if `THIRD_PARTY_NOTICES.md` lists components.
- [ ] Set a Support URL in App Store Connect.
- [ ] App Privacy answers in App Store Connect: **Data Not Collected.** Nothing leaves the device to us or to partners.
- [ ] Age rating questionnaire: 4+ (no gambling or trading inside the app).

## Standard checks for every release

- [ ] Version and build numbers bumped; `ITSAppUsesNonExemptEncryption` still accurate.
- [ ] App icon has no alpha channel; screenshots show the real current app.
- [ ] Every `NS…UsageDescription` string says exactly why the permission is needed.
- [ ] `PrivacyInfo.xcprivacy` lists every required-reason API in use (UserDefaults, file timestamps, disk space, system boot time, active keyboards) with the right reason codes, and is included in the app target.
- [ ] No unused entitlements; no debug-only test hooks reachable in Release.
- [ ] `legal/PRIVACY.md` matches what the code sends off the device.
