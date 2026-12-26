# Local dependencies for source builds

Portable players can skip these steps. The [SHA-256 list](SOURCE_REQUIRED.sha256) identifies the 30 files to restore before building. Paths start at the repository root.

1. From your authorized copy of [RexLiveless revision 444ef71ba3ee](https://github.com/masterspike52/RexLiveless/tree/444ef71ba3ee906526e7b96a5f442ceb1a7836fc), restore the 29 listed icons and gamerpics under `third_party/rexliveless/assets`.
2. Restore `sdk/runtime/xex/xex.cpp` from a matching [Xbox360XEXRecomp](https://github.com/TGP482/Xbox360XEXRecomp) SDK checkout. Check the exact digest before building. Keep the other SDK files from this project.
3. Run `sha256sum --check third_party/SOURCE_REQUIRED.sha256` from the repository root in a shell with GNU coreutils, or use PowerShell's `Get-FileHash -Algorithm SHA256` for each file.

Keep these dependencies local. The project preserves third-party notices. This snapshot grants no additional rights to the game or third-party materials.
