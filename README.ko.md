# Sceneit

[English](README.md) · [사용 설명서 PDF](docs/Sceneit-Guide-KO.pdf) · [Instagram](https://www.instagram.com/sceneit.shorts/)

Sceneit은 로블록스 플레이 영상과 상황 한 줄을 받아 장면을 고르고 한국어 또는 영어 자막을 붙이는 오픈소스 편집기입니다. 브라우저에서 컷과 자막을 고친 뒤 1080×1920 세로 MP4로 저장할 수 있습니다.

## 로그인 없이 시작하기

Apple Silicon Mac(M 시리즈)과 macOS 14 이상이 필요합니다. 배포 앱은 Developer ID로 서명하고 Apple 공증을 받았습니다.

1. [Mac 앱 다운로드 (.zip)](https://github.com/penguin-in-forest/Sceneit/releases/download/v0.1.0-macos.5/Sceneit-macos-arm64.zip) 후 압축을 풀고 `Sceneit.app`을 두 번 클릭합니다. 기본 브라우저에서 편집기가 열립니다. 영어로 열리면 오른쪽 위 **한국어**를 누르세요.
2. **로그인 없이 샘플 편집해 보기**를 누릅니다. 타임라인에서 컷이나 자막을 바꾸면 **편집 저장**을 누르세요.
3. **좋아요, 영상 뽑기**를 누르고 렌더링이 끝나면 **MP4 받기**를 누릅니다.

[![같은 로블록스 원본을 한 장면 형식으로 편집한 한국어·영어 결과](docs/demo/chihuahua-moment.jpg)](https://github.com/penguin-in-forest/Sceneit/releases/download/v0.1.0-macos.2/Sceneit-Chihuahua-KO-EN.mp4)

[이전 버전(v0.1.0-macos.2)의 치와와 한·영 편집 예시 보기 · 7초, 소리 있음](https://github.com/penguin-in-forest/Sceneit/releases/download/v0.1.0-macos.2/Sceneit-Chihuahua-KO-EN.mp4)

[성능 측정 결과와 재현 방법](docs/benchmark.md) · [오류 보고와 기여 방법](CONTRIBUTING.md)

## 내 영상 편집하기

### AI 연결

내 영상을 편집하려면 상단의 **AI 연결**을 누르고 연결 방식을 고릅니다.

| 연결 방식 | 설정 방법 |
|---|---|
| **ChatGPT** | Codex로 ChatGPT 계정에 로그인하고 **모델 사용**을 누릅니다. |
| **Claude** | Claude Code로 Anthropic 계정에 로그인하고 **모델 사용**을 누릅니다. |
| **API** | 키를 붙여넣으면 Sceneit이 공급자와 기본 이미지 입력 모델을 표시합니다. 키 형식만으로 구분하기 어려울 때는 발급처를 고른 뒤 **API 키 적용**을 누릅니다. 키의 유효성과 모델 접근 권한은 첫 편집에서 확인됩니다. |

계정 연결 메뉴에서 공식 도구 설치와 로그인을 시작할 수 있습니다. 새 프로젝트의 기본 모델과 이미 열린 프로젝트의 모델은 따로 저장됩니다. 화면에 입력한 API 키는 앱을 종료하면 지워집니다.

### 새 프로젝트에서 쇼츠 만들기

1. **새 프로젝트**에서 원본 영상을 추가하고 상황을 한 줄 적습니다. 예를 들어 “왁뿌에서 젤리, 뽁뽁이, 자판을 차례로 밟아 봤어.”
2. **쇼츠 프리셋**에서 **한국어** 또는 **English**를 고르고 자막 스타일 예시를 확인합니다. 한국어는 편집 형식을 자동으로 정합니다. 영어는 **자동**으로 두거나 게임 소개, 한 장면, 단계·비교·목록, 제작자 메시지, 1인칭 이야기 중 하나를 고를 수 있습니다.
3. **컷 편집 시작**을 누르고 컷을 확인한 뒤 **좋아요, 자막 넣기**를 누릅니다. 미리보기에서 **자막 위치**를 누르고 글씨를 끌어 옮길 수 있습니다. 타임라인에서 컷이나 자막을 고쳤다면 **편집 저장**을 누릅니다.
4. **좋아요, 영상 뽑기**를 누르고 완성된 MP4를 내려받습니다. 저장에 실패하면 **렌더링 다시 시도**로 기존 컷과 자막을 사용해 다시 저장합니다.

자막 단계의 **따라가는 반응 자막**에서 캐릭터 등 따라갈 위치와 문구를 선택할 수 있습니다. 작업은 Mac의 `~/Library/Application Support/Sceneit/work`에 보관됩니다.

### 빠른 편집과 내레이션

- **빠른 편집**은 기본으로 꺼져 있습니다. 새 프로젝트에서 ChatGPT(Codex)를 연결하고 한국어 프리셋을 선택한 뒤 **빠른 편집**을 켜면 컷과 자막을 한 번에 요청합니다. 성공하면 자막 단계에서 두 결과를 함께 확인하세요. 요청이나 결과 검사, 타임라인 생성에 실패하면 자동으로 컷부터 다시 고릅니다. 이때 AI 사용량이 추가될 수 있습니다. 컷을 확인하고 **좋아요, 자막 넣기**를 누르세요.
- **내레이션**은 자막 단계에서 편집 내용을 저장한 뒤 열 수 있습니다. 읽을 문구와 목소리, 예상 요청 수를 확인하고 **내레이션 추가**를 누르세요. 한국어는 제목과 반응 자막을 제외한 본문을 읽습니다. 영어는 게임 소개나 1인칭 이야기의 대본을 읽고 단어 자막을 음성에 맞춥니다. 선택한 음성 서비스(언어 공통 ElevenLabs, 한국어 전용 Typecast)에 문구가 전송되며 요금이 발생할 수 있습니다. 이 창에 입력한 키는 해당 작업에만 사용합니다.

## 소스에서 실행하기 (macOS)

Git과 Python 3.10 이상이 필요합니다.

```sh
git clone https://github.com/penguin-in-forest/Sceneit.git
cd Sceneit
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/get_filmcraft.py
.venv/bin/python -m sceneit_fc.app
```

터미널을 열어 둔 채 브라우저에서 [로컬 편집 화면](http://localhost:8000)을 엽니다. 다른 운영체제에서는 [FilmCraft CLI 빌드 안내](scripts/get_filmcraft.py)를 참고하세요.

Mac 앱 자체를 빌드하거나 서명하려면 [macOS 패키징 안내](macos/README.md)를 확인하세요.

명령줄에서도 같은 편집을 실행할 수 있습니다. 명령줄 기본 연결은 Claude Code이며, ChatGPT 계정은 `--model codex:`로 선택합니다.

```sh
.venv/bin/python -m sceneit_fc.run all gameplay --video clip.mp4 --preset roblox_ko --situation "왁뿌에서 젤리를 밟아 봤어"
```

## 편집 전에 알아두기

- **AI 사용량** · AI 편집을 시작하면 영상에서 추출한 화면과 상황 설명을 선택한 AI 공급자가 처리합니다. 계정의 이용 방식에 따라 사용량이 차감되거나 비용이 발생할 수 있습니다.
- **수정 내용 저장** · 자막만 다시 생성하면 직접 고친 컷이 유지됩니다. 컷을 다시 생성하면 타임라인이 새로 만들어져 직접 편집한 내용이 사라집니다.

## 라이선스와 피드백

Sceneit 코드와 문서는 [MIT 라이선스](LICENSE)를 따릅니다. 편집·렌더링에 사용하는 [FilmCraft](https://github.com/storytold/filmcraft)와 [동봉한 글꼴](sceneit_fc/assets/fonts)에는 각각의 라이선스가 적용됩니다. 왁뿌 데모 영상과 음원은 공개 허락을 받은 시연 자료로, MIT 라이선스 적용 대상에서 제외합니다.

설치나 편집 중 문제가 생기면 사용한 운영체제, 막힌 단계와 오류 메시지를 [GitHub Issues](https://github.com/penguin-in-forest/Sceneit/issues)에 알려 주세요. 로컬 테스트와 재현 정보는 [기여 안내](CONTRIBUTING.md)를 참고하세요.
