# UI fonts

Two font families, bundled in the repo so the UI runs with no network access (nothing is loaded from Google Fonts
or a CDN at runtime).

| file | family | role |
|---|---|---|
| `BeVietnamPro-Regular.woff2`, `-Medium`, `-SemiBold`, `-Bold` | Be Vietnam Pro 400 / 500 / 600 / 700 | all UI text |
| `SourceSerif4-Variable.woff2`, `SourceSerif4-Italic-Variable.woff2` | Source Serif 4 (variable, with italics) | bibliographic strings: reference entries, candidate comparisons, in-body citing sentences |

## Download source

Downloaded 2026-11-04 from the [google/fonts](https://github.com/google/fonts) repository, `main` branch:
- `ofl/bevietnampro/BeVietnamPro-{Regular,Medium,SemiBold,Bold}.ttf` and `ofl/bevietnampro/OFL.txt`.
  Original project: https://github.com/bettergui/BeVietnamPro.
- `ofl/sourceserif4/SourceSerif4[opsz,wght].ttf`, `ofl/sourceserif4/SourceSerif4-Italic[opsz,wght].ttf` and
  `ofl/sourceserif4/OFL.txt`. Original project: https://github.com/adobe-fonts/source-serif.

## License

Both fonts are under the **SIL Open Font License 1.1**:
- `OFL_BeVietnamPro.txt`: Copyright 2021 The Be Vietnam Pro Project Authors;
- `OFL_SourceSerif4.txt`: Copyright 2014 The Source Serif 4 Project Authors.

Neither license declares a "Reserved Font Name", so a subsetted build may keep the font name.

## Rebuilding

`python eval/ui/build_fonts.py --src <folder with the downloaded TTF files and OFL.txt, renamed to OFL_BeVietnamPro.txt / OFL_SourceSerif4.txt>`

This command needs `fonttools` + `brotli` (in `requirements-dev.txt`). It does two things:
- subsets the font to Latin + Vietnamese only, exporting woff2 (about 580 KB total);
- checks all 134 accented Vietnamese letters plus the sample sentence "Nguyễn Thị Hằng, Đại học Tôn Đức Thắng, ước
  lượng ỹ ữ ặ".

To just re-check files that already exist: `python eval/ui/build_fonts.py --check`.
