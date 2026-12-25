# Third-party software and integration notes

## Bundled software: three.js r160

The local renderer and GLB loading use the unmodified MIT-licensed upstream files from [three.js r160](https://github.com/mrdoob/three.js/tree/r160). Copyright © 2010–2023 three.js authors. See [the included MIT license](static/vendor/three-LICENSE.txt).

| Local file | Upstream file | Git blob SHA-1 |
|---|---|---|
| `static/vendor/three-r160.module.min.js` | `build/three.module.min.js` | `9807b610d02fd0a1833fa7ceae44239652c78f3c` |
| `static/vendor/loaders/GLTFLoader.js` | `examples/jsm/loaders/GLTFLoader.js` | `440ecb714846d41bcce840bec05eb9dcb5513793` |
| `static/vendor/utils/BufferGeometryUtils.js` | `examples/jsm/utils/BufferGeometryUtils.js` | `087878da3e5f593f586ea421da522fc0a8244c85` |
| `static/vendor/three-LICENSE.txt` | `LICENSE` | `d07e209686512b9ac93d7df5481a4a6f622093e7` |

This pinned version keeps dependencies local and requires no npm install or CDN. It is not a claim that r160 is current; future maintainers should review upstream updates and compatibility/security information before upgrading. No third-party examples, textures or characters are bundled.

## References and optional interoperability

- [LensBlock](https://github.com/ilcaretz/lensblock) (MIT) and [3D OpenPose Editor](https://github.com/ZhUyU1997/open-pose-editor) (MIT): inspiration for dual-view staging, pose reference editing and keyframes. Our interface, mannequins, posing math and shot integration are original implementations; their code/assets are not copied or shipped.
- [MediaPipe](https://github.com/google-ai-edge/mediapipe) (Apache-2.0): optional separately installed offline pose extraction adapter. The executable/model weights and their associated licenses are not bundled. Users can import MediaPipe's 33-landmark JSON directly.
- [Poly Haven](https://polyhaven.com/) and other sources: local GLB import supports legally obtained self-contained, uncompressed models. No asset catalog, files, external service requests or API code are included. Check the individual asset terms before redistribution.
- [OpenTimelineIO](https://github.com/AcademySoftwareFoundation/OpenTimelineIO) (Apache-2.0): our exporter creates planning-only OTIO JSON using documented interchange schemas, not a bundled OTIO library. Clip placeholders do not reference any media. Validate the format in the intended editor before relying on interchange.
