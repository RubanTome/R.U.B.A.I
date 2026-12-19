# Changelog

## [0.4.0](https://github.com/RubanTome/R.U.B.A.I/compare/rubai-v0.3.0...rubai-v0.4.0) (2026-12-19)


### ✨ Features

* act in the app while R.U.B.A.I is talking, with shorter answers ([#50](https://github.com/RubanTome/R.U.B.A.I/issues/50)) ([c80e28e](https://github.com/RubanTome/R.U.B.A.I/commit/c80e28e78433e9c7a9fff58fb224a068bce3400d))
* shorter answers and interrupting R.U.B.A.I by talking ([#51](https://github.com/RubanTome/R.U.B.A.I/issues/51)) ([66162f9](https://github.com/RubanTome/R.U.B.A.I/commit/66162f99b33e1663fde81981824fd22d38e93f25))
* **vision:** control R.U.B.A.I with hand gestures through the webcam ([#55](https://github.com/RubanTome/R.U.B.A.I/issues/55)) ([f775289](https://github.com/RubanTome/R.U.B.A.I/commit/f775289b716a30ee5405f3eaaec23d6a2c2fbfff))
* **voice:** make Eloise the default voice and clean up the voice list ([#52](https://github.com/RubanTome/R.U.B.A.I/issues/52)) ([db981ad](https://github.com/RubanTome/R.U.B.A.I/commit/db981ad95a86a18f7ca0344948227b7cd5597b16))
* **voice:** text-only answers to typed messages, say RUBAI as a word ([#56](https://github.com/RubanTome/R.U.B.A.I/issues/56)) ([53f86ff](https://github.com/RubanTome/R.U.B.A.I/commit/53f86ff430d0b99d48a041d102591287fc6efedd))
* **web:** press Space to talk, Space again to send, and remove the Call button ([#48](https://github.com/RubanTome/R.U.B.A.I/issues/48)) ([31fff2c](https://github.com/RubanTome/R.U.B.A.I/commit/31fff2cd201119ab974f3a2eb20a155c03b91b21))


### 🐛 Bug Fixes

* **call:** load the Silero plugin on the main thread (Windows) ([#41](https://github.com/RubanTome/R.U.B.A.I/issues/41)) ([3535629](https://github.com/RubanTome/R.U.B.A.I/commit/353562993c357ed7c279391523d202b58c51da06))
* **voice:** play Eloise with the listed Yvette voice and drop duplicates ([#53](https://github.com/RubanTome/R.U.B.A.I/issues/53)) ([c43821c](https://github.com/RubanTome/R.U.B.A.I/commit/c43821c45b3a5ce8186ba35005edcbb027068510))
* **web:** make the browser check for new scripts after an update ([#45](https://github.com/RubanTome/R.U.B.A.I/issues/45)) ([7b5908d](https://github.com/RubanTome/R.U.B.A.I/commit/7b5908d65191453fca0640090fc1f5f8837b28d7))
* **web:** version script URLs so an update never mixes old and new files ([#46](https://github.com/RubanTome/R.U.B.A.I/issues/46)) ([6d468e3](https://github.com/RubanTome/R.U.B.A.I/commit/6d468e300f1ea23631add694bd69035c6257d719))


### ⚡ Performance

* **brain:** answer calendar questions without a restart or a ToolSearch step ([#47](https://github.com/RubanTome/R.U.B.A.I/issues/47)) ([ea70b08](https://github.com/RubanTome/R.U.B.A.I/commit/ea70b088b852a51c27492f9c5254ea8386828a59))
* cut the tokens of actions and simple questions ([#54](https://github.com/RubanTome/R.U.B.A.I/issues/54)) ([c4821c3](https://github.com/RubanTome/R.U.B.A.I/commit/c4821c338f16fa9f33071b9798955f788526dc24))
* turn Haiku's thinking off and retry slow voice requests ([#49](https://github.com/RubanTome/R.U.B.A.I/issues/49)) ([1f669ca](https://github.com/RubanTome/R.U.B.A.I/commit/1f669ca611082b4c818ca7f6f609090d09934e15))
* **voice:** say a quick acknowledgment while the answer is coming ([#44](https://github.com/RubanTome/R.U.B.A.I/issues/44)) ([62d441e](https://github.com/RubanTome/R.U.B.A.I/commit/62d441e7c84a2a4b85ad606d9b5ec8cd0a568207))
* **voice:** show the response time and start speaking sooner ([#42](https://github.com/RubanTome/R.U.B.A.I/issues/42)) ([88d22e7](https://github.com/RubanTome/R.U.B.A.I/commit/88d22e7c68a877eb42efd407669a8c81902445f2))


### 📝 Documentation

* host R.U.B.A.I on a NetBird network with HTTPS ([#40](https://github.com/RubanTome/R.U.B.A.I/issues/40)) ([fffa8be](https://github.com/RubanTome/R.U.B.A.I/commit/fffa8be898ee68a6304078a39275e6ef82b76717))

## [0.3.0](https://github.com/RubanTome/R.U.B.A.I/compare/rubai-v0.2.0...rubai-v0.3.0) (2026-12-19)


### ✨ Features

* Brain section, a 3D brain of your Notion notes ([#24](https://github.com/RubanTome/R.U.B.A.I/issues/24)) ([7e66299](https://github.com/RubanTome/R.U.B.A.I/commit/7e662993061f0b2dd340fb140440d0ac72bceb0b))
* **call:** talk to R.U.B.A.I from anywhere with a LiveKit call mode ([#39](https://github.com/RubanTome/R.U.B.A.I/issues/39)) ([898c47c](https://github.com/RubanTome/R.U.B.A.I/commit/898c47c870e79325d80922124f9730c4d8fba120))
* drive the whole app by voice with almost no tokens ([#26](https://github.com/RubanTome/R.U.B.A.I/issues/26)) ([33d030c](https://github.com/RubanTome/R.U.B.A.I/commit/33d030cbc9160564d94670f0dfbfb2f03c520296))
* **pc:** R.U.B.A.I controls your computer, here or through a PC agent ([#38](https://github.com/RubanTome/R.U.B.A.I/issues/38)) ([4c7a07a](https://github.com/RubanTome/R.U.B.A.I/commit/4c7a07a19b2f5d9cce9460dfd3077d1010f1e6cc))
* R.U.B.A.I emblem as a living logo, favicon and section navigation ([#23](https://github.com/RubanTome/R.U.B.A.I/issues/23)) ([0aa65f9](https://github.com/RubanTome/R.U.B.A.I/commit/0aa65f91cb4e325bab09059cd149ac2c538a53c7))
* run the agent with a local model and MCP plugins ([#30](https://github.com/RubanTome/R.U.B.A.I/issues/30)) ([ed43fab](https://github.com/RubanTome/R.U.B.A.I/commit/ed43fabfd19f7e941324f6a4623bbcbcfc5cb454))
* swappable brains (Claude Code, Claude API, Ollama, OpenAI-compatible) ([#20](https://github.com/RubanTome/R.U.B.A.I/issues/20)) ([627dc8c](https://github.com/RubanTome/R.U.B.A.I/commit/627dc8c6c73e3f1488107517d284b43f61d61c87))
* the AI drives the whole app with tools in its agent loop ([#28](https://github.com/RubanTome/R.U.B.A.I/issues/28)) ([c34c2c6](https://github.com/RubanTome/R.U.B.A.I/commit/c34c2c633179824fc02a38d390b19d99744aefc9))
* **ui:** liquid glass redesign with the J.A.R.V.I.S mood ([#29](https://github.com/RubanTome/R.U.B.A.I/issues/29)) ([ee27897](https://github.com/RubanTome/R.U.B.A.I/commit/ee27897026f55ac9df40304d00fb833afba478cc))
* voice-first home page with optional saved conversations in folders ([#22](https://github.com/RubanTome/R.U.B.A.I/issues/22)) ([d25ba49](https://github.com/RubanTome/R.U.B.A.I/commit/d25ba499e1fa3a08bd99d686624fec981254ada8))
* **voice:** speak answers while they are written, with a Jarvis style voice ([#37](https://github.com/RubanTome/R.U.B.A.I/issues/37)) ([14f4123](https://github.com/RubanTome/R.U.B.A.I/commit/14f41233fe418aeff8e67e3189f79184a722439a))

## [0.2.0](https://github.com/RubanTome/R.U.B.A.I/compare/rubai-v0.1.0...rubai-v0.2.0) (2026-12-12)


### ✨ Features

* only load the connectors a question talks about ([#19](https://github.com/RubanTome/R.U.B.A.I/issues/19)) ([c84070c](https://github.com/RubanTome/R.U.B.A.I/commit/c84070c0f1568d6ae33ad9e0787f87a89e808f68))


### ⚡ Performance

* cut the tokens of each answer by loading connector tools on demand ([#15](https://github.com/RubanTome/R.U.B.A.I/issues/15)) ([d4cc20e](https://github.com/RubanTome/R.U.B.A.I/commit/d4cc20e98edc876467fc76ffe0c636d5b1361cfe))
* cut the tokens of each answer further ([#17](https://github.com/RubanTome/R.U.B.A.I/issues/17)) ([ae39113](https://github.com/RubanTome/R.U.B.A.I/commit/ae39113a6cf6ecd3f3eca6e78bcfe73c9d61ad4e))
* turn off unused connectors and thinking for good ([#18](https://github.com/RubanTome/R.U.B.A.I/issues/18)) ([49dbbec](https://github.com/RubanTome/R.U.B.A.I/commit/49dbbec635d5a2066e7a8a9102cbdf872b9fa282))

## 0.1.0 (2026-12-12)


### ✨ Features

* choose the Claude model (Opus, Sonnet, Haiku) in the app ([#8](https://github.com/RubanTome/R.U.B.A.I/issues/8)) ([7cb6a9a](https://github.com/RubanTome/R.U.B.A.I/commit/7cb6a9a43fd660fa66dacd9eba116445ba995cff))
* first version of R.U.B.A.I (push-to-talk voice assistant) ([#4](https://github.com/RubanTome/R.U.B.A.I/issues/4)) ([0f15020](https://github.com/RubanTome/R.U.B.A.I/commit/0f15020ee769ff1321d9d6d555eaf74b6fe3ae35))
* live Whisper transcription and faster CPU decoding ([#10](https://github.com/RubanTome/R.U.B.A.I/issues/10)) ([d081740](https://github.com/RubanTome/R.U.B.A.I/commit/d081740788dcc65f57aacb25f6e7f2ecd7211970))
* natural male and female voices that sound the same in every browser ([#9](https://github.com/RubanTome/R.U.B.A.I/issues/9)) ([6b032b8](https://github.com/RubanTome/R.U.B.A.I/commit/6b032b8a0f1670a693ffc4a5bba614a1a2f9f47e))
* show the tokens used for each answer, live ([#12](https://github.com/RubanTome/R.U.B.A.I/issues/12)) ([bfd3466](https://github.com/RubanTome/R.U.B.A.I/commit/bfd3466516534ce6549de1c575d846ae74aaba68))
* transcribe speech locally with Whisper so it works in every browser ([#5](https://github.com/RubanTome/R.U.B.A.I/issues/5)) ([cf6f7dc](https://github.com/RubanTome/R.U.B.A.I/commit/cf6f7dcc646b1cf171564fca1c0824bfca9de68f))
* use the apps connected to your Claude account ([#11](https://github.com/RubanTome/R.U.B.A.I/issues/11)) ([51a0871](https://github.com/RubanTome/R.U.B.A.I/commit/51a0871f779e32415548f7c7c020ee412333970d))


### 🐛 Bug Fixes

* align Whisper settings with OpenJarvis for better accuracy ([#7](https://github.com/RubanTome/R.U.B.A.I/issues/7)) ([5045bdd](https://github.com/RubanTome/R.U.B.A.I/commit/5045bdd905294714b6e6f4f3463b994fccc793da))
* use browser speech recognition when available and improve Whisper ([#6](https://github.com/RubanTome/R.U.B.A.I/issues/6)) ([b00ee31](https://github.com/RubanTome/R.U.B.A.I/commit/b00ee314c146616ab1f9a1809e48e875539de65d))

## Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this project adheres to [Semantic Versioning](https://semver.org/). This file is updated automatically by [release-please](https://github.com/googleapis/release-please) from commit messages ([Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/)): do not edit it by hand.
