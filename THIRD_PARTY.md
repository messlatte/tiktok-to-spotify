# Third-party code

## SoundCache (MIT)

`tiktok_to_spotify/export_reader.py` takes its logic from SoundCache: the regex for the TikTok music id in a sound
link, and the list of known export shapes plus the recursive search for `FavoriteSoundList`
(`src/sound_vault/importers/tiktok_archive.py`). The code here is a rewrite, not a copy; the regex got one added
lookahead (see the comment in the file).

Source: https://github.com/lelanddutcher/SoundCache

```
MIT License

Copyright (c) 2026 Leland Dutcher

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## omkarcloud/tiktok-scraper (MIT): idea only

The field mapping of `tt2dsp.tt_to_dsp_song_infos[]` (`platform 1` = Apple Music, `platform 3` = Spotify) in
`tiktok_to_spotify/tiktok_metadata.py` (and its Node.js reference `node/metadata_logic.mjs`) follows
`tiktok/parsers.py` of https://github.com/omkarcloud/tiktok-scraper. No code was copied.

## Playwright (Apache-2.0)

Installed by pip as a dependency of the tool (and by `npm ci` for the developer tests), not shipped in this
repository: https://github.com/microsoft/playwright
