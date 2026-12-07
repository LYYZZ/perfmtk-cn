#!/usr/bin/env python3
"""Apply the Simplified-Chinese localization to a PerfMTK-Manager source tree.

Two upstream layouts are supported, picked automatically:

  ARB layout      (upstream >= 9.0.0)  lib/l10n/app_en.arb + l10n.yaml, Flutter's
                                       gen-l10n generates lib/l10n/generated/*.
  Legacy layout   (upstream <= 8.9.x)  lib/localization/app_locales.dart with
                                       hand-written `en` / `es` maps.

In both cases the Chinese text lives in tools/zh_strings.json, keyed by the same
identifiers upstream uses, and untranslated keys fall back to the English text so a
build never fails just because upstream added a string.

ARB mode writes lib/l10n/app_zh.arb; pubspec.yaml has `generate: true`, so
`flutter build` (or an explicit `flutter gen-l10n`) produces
`AppLocalizationsZh` and adds `zh` to `supportedLocales`. Upstream's LocaleNotifier
validates the chosen code against `supportedLocales` and falls back to the platform
language, so a Chinese system picks zh up automatically.

Usage:
    python tools/apply_zh.py <repo-root>
    python tools/apply_zh.py <repo-root> --check-only     # report, change nothing
    python tools/apply_zh.py <repo-root> --extract        # legacy layout only
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

STRINGS_FILE = Path("tools/zh_strings.json")

# ---------------------------------------------------------------- legacy layout
LOCALE_FILE = Path("lib/localization/app_locales.dart")
APP_FILE = Path("lib/app.dart")
PICKER_FILE = Path("lib/presentation/widgets/language_selection_sheet.dart")
SETTINGS_FILE = Path("lib/presentation/screens/settings_screen.dart")

EN_START = re.compile(r"static const Map<String,\s*dynamic>\s+en\s*=\s*\{")
ZH_START = re.compile(r"static const Map<String,\s*dynamic>\s+zh\s*=\s*\{")
MAP_ENTRY = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.+?)\s*,\s*$")

# ------------------------------------------------------------------ ARB layout
ARB_DIR = Path("lib/l10n")
EN_ARB = ARB_DIR / "app_en.arb"
ZH_ARB = ARB_DIR / "app_zh.arb"
PICKER_FILE_V2 = Path("lib/features/settings/presentation/widgets/language_selection_sheet.dart")
SETTINGS_FILE_V2 = Path("lib/features/settings/presentation/settings_screen.dart")

# Must match the Flutter version pinned in .github/workflows/build-zh.yml.
# Taken from that Flutter's own android templates (gradle_utils.dart:
# templateDefaultGradleVersion / templateAndroidGradlePluginVersion /
# templateKotlinGradlePluginVersion) plus the minimum Gradle the Flutter tool
# enforces (9.3.1 as of 3.44.x).
GRADLE_VERSION = "9.3.1"
AGP_VERSION = "9.0.1"
KOTLIN_VERSION = "2.3.20"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


def load_translations(repo: Path) -> dict[str, str]:
    path = repo / STRINGS_FILE
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


# --------------------------------------------------------------------- ARB mode
def patch_picker_v2(repo: Path) -> str:
    """Add the 简体中文 row to the language sheet (after the Spanish one)."""
    path = repo / PICKER_FILE_V2
    if not path.exists():
        return f"[warn] {PICKER_FILE_V2}: not found, skipped"
    text = read(path)
    if "code: 'zh'" in text:
        return f"{PICKER_FILE_V2}: Chinese entry already present"
    anchor = re.search(r"( *)(\(code: 'es'[^\n]*\),\n)", text)
    if not anchor:
        return f"[warn] {PICKER_FILE_V2}: cannot find the es entry anchor, skipped"
    indent = anchor.group(1)
    entry = (
        f"{indent}(code: 'zh', icon: '\U0001F1E8\U0001F1F3', "
        "title: '简体中文', subtitle: 'Chinese'),\n"
    )
    write(path, text[: anchor.end()] + entry + text[anchor.end():])
    return f"{PICKER_FILE_V2}: added the Chinese entry"


def patch_settings_v2(repo: Path) -> str:
    """Give the current language a Chinese display name in the settings screen."""
    path = repo / SETTINGS_FILE_V2
    if not path.exists():
        return f"[warn] {SETTINGS_FILE_V2}: not found, skipped"
    text = read(path)
    if "case 'zh':" in text:
        return f"{SETTINGS_FILE_V2}: Chinese display name already present"
    anchor = re.search(r"( *)case 'en':", text)
    if not anchor:
        return f"[warn] {SETTINGS_FILE_V2}: case 'en' anchor not found, skipped"
    indent = anchor.group(1)
    insert = f"{indent}case 'zh':\n{indent}  return '简体中文';\n"
    write(path, text[: anchor.start()] + insert + text[anchor.start():])
    return f"{SETTINGS_FILE_V2}: added the Chinese display name"


def run_arb_mode(repo: Path, translations: dict[str, str], check_only: bool) -> int:
    en_path = repo / EN_ARB
    en = json.loads(read(en_path))

    keys = [k for k in en if not k.startswith("@")]
    missing = sorted(k for k in keys if k not in translations)
    stale = sorted(k for k in translations if k not in en)

    if check_only:
        print(f"[arb] en keys: {len(keys)}  translated: {len(keys) - len(missing)}")
        if missing:
            print("[arb] untranslated (English fallback):", ", ".join(missing))
        if stale:
            print("[arb] stale keys in zh_strings.json:", ", ".join(stale))
        return 0

    out: dict[str, object] = {"@@locale": "zh"}
    for key, value in en.items():
        if key == "@@locale":
            # Must stay "zh": copying the template's value would declare this file
            # as English and gen-l10n would either complain or emit the wrong class.
            continue
        if key.startswith("@"):
            # Carry the placeholder declarations over so gen-l10n validates them.
            out[key] = value
        else:
            out[key] = translations.get(key, value)

    write(repo / ZH_ARB, json.dumps(out, ensure_ascii=False, indent=2) + "\n")
    print(
        f"{ZH_ARB}: wrote {len(keys) - len(missing)} translated / {len(keys)} total keys"
    )
    print(patch_picker_v2(repo))
    print(patch_settings_v2(repo))

    # The same host-environment fixes the legacy layout needs apply here too.
    # Upstream 9.0.0 still pins android/gradle.properties to the author's Windows
    # JDK, which makes every Gradle run outside his machine die with
    # "Java home supplied is invalid".
    compat = drop_unsupported_api(repo)
    if compat:
        print(compat)

    gradle = normalize_gradle_properties(repo)
    if gradle:
        print(gradle)

    for msg in normalize_android_toolchain(
        repo, GRADLE_VERSION, AGP_VERSION, KOTLIN_VERSION
    ):
        print(msg)

    kotlin_dsl = normalize_kotlin_dsl(repo)
    if kotlin_dsl:
        print(kotlin_dsl)

    proguard = ensure_proguard_rules(repo)
    if proguard:
        print(proguard)

    if missing:
        print(f"[note] {len(missing)} new untranslated key(s) currently show English:")
        print("       " + ", ".join(missing))
    if stale:
        print(f"[note] {len(stale)} stale key(s) in zh_strings.json (safe to drop): {', '.join(stale)}")
    return 0


# ------------------------------------------------------------------ legacy mode
def parse_dart_string(raw: str) -> str:
    """Parse a single-quoted or double-quoted Dart string literal."""
    raw = raw.strip()
    if not raw or raw[0] not in "'\"":
        return raw
    quote = raw[0]
    out: list[str] = []
    i = 1
    while i < len(raw):
        ch = raw[i]
        if ch == "\\" and i + 1 < len(raw):
            nxt = raw[i + 1]
            out.append({"n": "\n", "t": "\t", "r": "\r"}.get(nxt, nxt))
            i += 2
            continue
        if ch == quote:
            break
        out.append(ch)
        i += 1
    return "".join(out)


def to_dart_string(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n")
    return f"'{escaped}'"


def find_map_block(lines: list[str], start_re: re.Pattern[str]) -> tuple[int, int] | None:
    """Return (first_entry_index, closing_brace_index) for a map declaration."""
    start = None
    for i, line in enumerate(lines):
        if start_re.search(line):
            start = i
            break
    if start is None:
        return None
    for j in range(start + 1, len(lines)):
        if lines[j].strip() == "};":
            return start + 1, j
    return None


def collect_entries(lines: list[str], start: int, end: int) -> dict[str, str]:
    entries: dict[str, str] = {}
    for line in lines[start:end]:
        m = MAP_ENTRY.match(line)
        if m:
            entries[m.group(1)] = parse_dart_string(m.group(2))
    return entries


def strip_existing_zh(text: str) -> str:
    """Remove a previously generated zh map so we can regenerate it cleanly."""
    lines = text.split("\n")
    block = find_map_block(lines, ZH_START)
    if block is None:
        return text
    start, closing = block
    del lines[start - 1 : closing + 1]
    if start - 1 < len(lines) and lines[start - 1].strip() == "" and start - 2 >= 0 and lines[start - 2].strip() == "":
        del lines[start - 1]
    return "\n".join(lines)


def registration_patches(repo: Path) -> list[str]:
    """Apply the three small registration edits. Returns a list of messages."""
    messages: list[str] = []

    # 1) lib/app.dart - register the locale and default to it for zh systems
    app = repo / APP_FILE
    text = read(app)
    if "MapLocale('zh'" not in text:
        anchor = re.search(r"( *)(const MapLocale\('es',\s*AppLocale\.es\),\n)", text)
        if not anchor:
            raise SystemExit(f"[FAIL] {APP_FILE}: cannot find the es MapLocale anchor")
        indent = anchor.group(1)
        text = text[: anchor.end()] + f"{indent}const MapLocale('zh', AppLocale.zh),\n" + text[anchor.end():]
        messages.append(f"{APP_FILE}: registered MapLocale('zh')")
    else:
        messages.append(f"{APP_FILE}: MapLocale('zh') already present")

    if "systemLanguage == 'zh'" not in text:
        old = re.search(r"initLanguageCode:\s*systemLanguage == 'es' \? 'es' : 'en',", text)
        if old:
            text = text.replace(
                old.group(0),
                "initLanguageCode: systemLanguage == 'es'\n"
                "          ? 'es'\n"
                "          : (systemLanguage == 'zh' ? 'zh' : 'en'),",
            )
            messages.append(f"{APP_FILE}: default to zh for Chinese systems")
        else:
            messages.append(f"[warn] {APP_FILE}: initLanguageCode anchor not found, skipped")
    write(app, text)

    # 2) language picker sheet
    picker = repo / PICKER_FILE
    text = read(picker)
    if "code: 'zh'" not in text:
        anchor = re.search(r"( *)(\(code: 'es'[^\n]*\),\n)", text)
        if not anchor:
            raise SystemExit(f"[FAIL] {PICKER_FILE}: cannot find the es entry anchor")
        indent = anchor.group(1)
        text = (
            text[: anchor.end()]
            + f"{indent}(code: 'zh', icon: '\U0001F1E8\U0001F1F3', title: '简体中文', subtitle: 'Chinese'),\n"
            + text[anchor.end():]
        )
        messages.append(f"{PICKER_FILE}: added the Chinese entry")
    else:
        messages.append(f"{PICKER_FILE}: Chinese entry already present")
    write(picker, text)

    # 3) settings screen - display name for the current language
    settings = repo / SETTINGS_FILE
    text = read(settings)
    if "case 'zh':" not in text:
        anchor = re.search(r"( *)case 'en':", text)
        if not anchor:
            messages.append(f"[warn] {SETTINGS_FILE}: case 'en' anchor not found, skipped")
        else:
            indent = anchor.group(1)
            text = (
                text[: anchor.start()]
                + f"{indent}case 'zh':\n{indent}  return '简体中文';\n"
                + text[anchor.start():]
            )
            messages.append(f"{SETTINGS_FILE}: added the Chinese display name")
    else:
        messages.append(f"{SETTINGS_FILE}: Chinese display name already present")
    write(settings, text)

    return messages


def drop_unsupported_api(repo: Path) -> str | None:
    """ScrollCacheExtent exists only in newer Flutter SDKs. Dropping the argument is
    safe: it is a scroll pre-render hint, not behaviour."""
    candidates = [
        repo / "lib/presentation/screens/app_profiles_screen.dart",
        repo / "lib/features/app_profiles/presentation/app_profiles_screen.dart",
    ]
    for target in candidates:
        if not target.exists():
            continue
        text = read(target)
        if "scrollCacheExtent" not in text:
            return None
        write(target, "\n".join(line for line in text.split("\n") if "scrollCacheExtent" not in line))
        return f"{target.relative_to(repo)}: removed scrollCacheExtent (needs a newer Flutter SDK)"
    return None


def normalize_android_toolchain(
    repo: Path, gradle: str, agp: str, kotlin: str
) -> list[str]:
    """Align the Android toolchain with what the pinned Flutter expects.

    Upstream 9.0.0 ships Gradle 8.14 + AGP 8.11.1, which only works on the Flutter
    that was current when it was released. The Flutter we pin (3.44.x, the first
    line with Dart 3.12 that `animations ^3.0.0` requires) refuses Gradle below
    9.3.1 and its own template uses AGP 9.0.1, so both have to move together.
    """
    messages: list[str] = []

    wrapper = repo / "android/gradle/wrapper/gradle-wrapper.properties"
    if wrapper.exists():
        text = read(wrapper)
        new = re.sub(
            r"gradle-\d+(?:\.\d+)*-(?:all|bin)\.zip", f"gradle-{gradle}-all.zip", text
        )
        if new != text:
            write(wrapper, new)
            messages.append(f"{wrapper.relative_to(repo)}: Gradle -> {gradle}")

    settings = repo / "android/settings.gradle.kts"
    if settings.exists():
        text = read(settings)
        new = re.sub(
            r'id\("com\.android\.application"\)\s+version\s+"[^"]+"',
            f'id("com.android.application") version "{agp}"',
            text,
        )
        new = re.sub(
            r'id\("org\.jetbrains\.kotlin\.android"\)\s+version\s+"[^"]+"',
            f'id("org.jetbrains.kotlin.android") version "{kotlin}"',
            new,
        )
        if new != text:
            write(settings, new)
            messages.append(
                f"{settings.relative_to(repo)}: AGP -> {agp}, Kotlin -> {kotlin}"
            )

    return messages


def normalize_kotlin_dsl(repo: Path) -> str | None:
    """AGP 9 dropped the `android { kotlinOptions { ... } }` block.

    Flutter 3.44's own template sets the JVM target with a top-level
    `kotlin { compilerOptions { jvmTarget = ... } }` instead, so mirror that.
    """
    path = repo / "android/app/build.gradle.kts"
    if not path.exists():
        return None
    text = read(path)
    original = text

    text = re.sub(r"\n[ \t]*kotlinOptions\s*\{[^}]*\}\n", "\n", text)
    if "compilerOptions" not in text:
        text = text.replace(
            "flutter {",
            "kotlin {\n"
            "    compilerOptions {\n"
            "        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17\n"
            "    }\n"
            "}\n\n"
            "flutter {",
            1,
        )

    if text == original:
        return None
    write(path, text)
    return "android/app/build.gradle.kts: kotlinOptions -> top-level kotlin.compilerOptions"


PROGUARD_FILE = Path("android/app/proguard-rules.pro")
PROGUARD_CONTENT = """# Generated by tools/apply_zh.py.
# android/app/build.gradle.kts sets isMinifyEnabled = true and points R8 at this
# file, but upstream never commits it, so the release build dies with
# "Supplied proguard configuration does not exist". Flutter's embedding ships its
# own consumer rules; these keeps are the belt-and-braces layer for R8.
-keep class io.flutter.** { *; }
-keep class com.perfmtk.manager.** { *; }
-keepattributes *Annotation*

# Flutter's embedding references Play Core deferred-component classes, but this
# app has no play:core dependency, so R8 aborts with
# "Missing class com.google.android.play.core.splitcompat.SplitCompatApplication".
# Deferred components are not used here, so silencing the warning is safe.
-dontwarn com.google.android.play.core.**
"""


def ensure_proguard_rules(repo: Path) -> str | None:
    path = repo / PROGUARD_FILE
    if path.exists():
        return None
    write(path, PROGUARD_CONTENT)
    return f"{PROGUARD_FILE}: created (referenced by build.gradle.kts but missing upstream)"


def normalize_gradle_properties(repo: Path) -> str | None:
    """Upstream ships android/gradle.properties pinned to the author's own JDK:
        org.gradle.java.home=C:\\Program Files\\Android\\openjdk\\jdk-21.0.8
    That path only exists on his Windows machine, so every build elsewhere dies with
    "Java home supplied is invalid". Drop the line and let the runner's JDK be used."""
    path = repo / "android/gradle.properties"
    if not path.exists():
        return None
    lines = read(path).split("\n")
    kept = [line for line in lines if not line.strip().startswith("org.gradle.java.home")]
    if len(kept) == len(lines):
        return None
    write(path, "\n".join(kept))
    return "android/gradle.properties: removed org.gradle.java.home (author's local JDK path)"


def run_legacy_mode(repo: Path, translations: dict[str, str], flags: set[str]) -> int:
    locale_text = strip_existing_zh(read(repo / LOCALE_FILE))
    lines = locale_text.split("\n")
    block = find_map_block(lines, EN_START)
    if block is None:
        print("[FAIL] cannot locate the `en` map in app_locales.dart")
        return 1
    english = collect_entries(lines, *block)

    strings_path = repo / STRINGS_FILE
    if "--extract" in flags:
        zh_block = find_map_block(read(repo / LOCALE_FILE).split("\n"), ZH_START)
        if zh_block is None:
            print("[FAIL] --extract needs an existing zh map")
            return 1
        existing = collect_entries(read(repo / LOCALE_FILE).split("\n"), *zh_block)
        strings_path.parent.mkdir(parents=True, exist_ok=True)
        strings_path.write_text(
            json.dumps(existing, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(f"extracted {len(existing)} translated strings -> {STRINGS_FILE}")
        return 0

    missing = sorted(k for k in english if k not in translations)
    stale = sorted(k for k in translations if k not in english)

    if "--check-only" in flags:
        print(f"en keys: {len(english)}  translated: {len(english) - len(missing)}")
        if missing:
            print("missing translations:", ", ".join(missing))
        if stale:
            print("stale translations:", ", ".join(stale))
        return 0

    body = ["  // Simplified Chinese (zh) - generated by tools/apply_zh.py", "  static const Map<String, dynamic> zh = {"]
    for key in english:
        value = translations.get(key) or english[key]
        body.append(f"    {key}: {to_dart_string(value)},")
    body.append("  };")
    body.append("")

    lines = locale_text.split("\n")
    insert_at = None
    for i, line in enumerate(lines):
        if "static String getValue" in line:
            insert_at = i
            break
    if insert_at is None:
        print("[FAIL] cannot find the getValue() anchor in app_locales.dart")
        return 1
    while insert_at > 0 and lines[insert_at - 1].strip() == "":
        insert_at -= 1
    lines[insert_at:insert_at] = body
    write(repo / LOCALE_FILE, "\n".join(lines))
    print(f"app_locales.dart: wrote zh map with {len(english)-len(missing)} translated / {len(english)} total keys")

    for msg in registration_patches(repo):
        print(msg)

    compat = drop_unsupported_api(repo)
    if compat:
        print(compat)

    gradle = normalize_gradle_properties(repo)
    if gradle:
        print(gradle)

    if missing:
        print(f"[note] {len(missing)} new untranslated key(s) currently show English:")
        print("       " + ", ".join(missing))
    if stale:
        print(f"[note] {len(stale)} stale key(s) in zh_strings.json (safe to drop): {', '.join(stale)}")

    return 0


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    if not args:
        print(__doc__)
        return 2

    repo = Path(args[0]).resolve()
    translations = load_translations(repo)

    if (repo / EN_ARB).exists():
        return run_arb_mode(repo, translations, "--check-only" in flags)

    if (repo / LOCALE_FILE).exists():
        return run_legacy_mode(repo, translations, flags)

    print(f"[FAIL] neither {EN_ARB} nor {LOCALE_FILE} exists under {repo}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
