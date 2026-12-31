# The launcher's fonts

(CATONIX "Stage" look) Font files under the SIL Open Font License 1.1 (`OFL.txt` beside each family; none declares
a Reserved Font Name), unmodified. They are built into the launcher (`ttt2_launcher_fonts`, see
`cmake/EmbedFiles.cmake`), so no font file is installed beside it.

| Family | Upstream | Version | Files |
|---|---|---|---|
| Inter, Inter Display | https://github.com/rsms/inter (as packaged by Debian/Ubuntu `fonts-inter` 4.0+ds-1) | 4.0 | Display BlackItalic, ExtraBoldItalic, BoldItalic, ExtraBold; Medium, SemiBold, Bold |
| JetBrains Mono | https://github.com/JetBrains/JetBrainsMono (`fonts/ttf/`) | commit `19371302b95d218af43299bce79ddbddd0bc364d` | Regular, Bold |

SHA-256 of each file:

```
00fd6f4691ee8884a33b46bf45851b341927c37c30064f558e1befb242971c49  Inter/Inter-Bold.otf
1e65171fccd6f445b7742728454620ec2867356c849af78e71bf2c4f0e3d97ba  Inter/Inter-Medium.otf
bd68706b7bf8b3c580ae57685a2116bb1704b3a9998309ccfec7cd486f8a593e  Inter/Inter-SemiBold.otf
486c8d283540fca65531ac597f8d5a2c0c2390d0c23a9032d57384cc6198b26e  Inter/InterDisplay-BlackItalic.otf
b270376b86cf881f884c299f1fe10572b9410cf0fb8ed8f94a1bfb898a1bb6ee  Inter/InterDisplay-BoldItalic.otf
7f233cb770bedfb0e4d1d5bada87dade7505513b020ca4b1ae2566fa358263b4  Inter/InterDisplay-ExtraBold.otf
443df67d13e08803d8834234b717724b6e6c9667fd723bdbad2a827a6b5f6d12  Inter/InterDisplay-ExtraBoldItalic.otf
aa7054a24381076da78a0313583605b6268b7e6fb1a5701191154feee15083c7  Inter/OFL.txt
d22c4f3821d725eb01210d278d95dfcfcaadc34699a06658d47c8a5cc5830ada  JetBrainsMono/JetBrainsMono-Bold.ttf
e6fd0d7e91550b3ed2b735d4312474362c4716edc4fc0577a0f61ed782d5aed1  JetBrainsMono/JetBrainsMono-Regular.ttf
a76abf002c49097d146e86740a3105a5d00450b1592e820a1109a8c5680cd697  JetBrainsMono/OFL.txt
```
