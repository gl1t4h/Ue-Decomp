# 08 - Scope: what may live in this repository

This repository is **code and documentation only**. That is not a formality; it is what keeps
the project usable.

## Never commit

- Any `.uasset`, `.uexp`, `.ubulk`, `.umap`, `.pak`, `.utoc`, `.ucas`, `.sig`
- Extracted meshes, textures, audio, video, fonts, data tables, locres files
- Reconstructed project content (`Content/`), even "just placeholders" copied from a game
- AES keys, `.usmap` mappings lifted from a shipped game, decryption scripts bundled with keys
- Screenshots containing copyrighted art, or README illustrations made from game frames

The `.gitignore` blocks all of these patterns. If something slips in, remove it from history -
a later commit deleting it does not remove it from the pack.

## Always fine

- The tools in `tools/`, the scripts in `scripts/`, the docs in `docs/`
- Hand-written example files with invented content (`examples/`)
- Tool URLs, install instructions, version tables, command lines
- Notes about how a *format* works, written in your own words
- Bug reports about a tool, with no game payload attached

## The line, stated plainly

Reverse engineering software you possess, for interoperability, modding, preservation, study or
research, is established practice: it is how emulators, mod loaders, format libraries, save
editors and this whole scene exist. What crosses the line is **distribution of the copyrighted
content itself** - shipping someone else's assets, or the keys that unlock them, in a public
repository.

So: extract on your own machine, keep it out of git, publish the method and the tooling. That is
what this repo is for.

If you are contributing and unsure whether a file is content or tooling, treat it as content and
leave it out. Nothing in this project needs it.
