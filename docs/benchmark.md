# Sceneit 성능 측정

## 로블록스 원본에서 MP4까지

2026년 12월 11일, 로블록스 치와와 원본 1개를 새 프로젝트에서 `roblox_en`으로 자동 편집했습니다.

| 측정 조건 | 값 |
| --- | --- |
| Sceneit 소스 | [`301d355`](https://github.com/penguin-in-forest/Sceneit/commit/301d3552280cce532c6e10caae5ec4d1c65a242a) |
| 실행 환경 | Apple M1 Pro · 16GB · macOS 26.5.2 · Python 3.13.7 |
| AI 연결 | Claude Code 2.1.334 · `--model sonnet` · 응답 모델 `claude-sonnet-5-5` |
| 영상 엔진 | FilmCraft CLI 0.19.0 · GPU 설정 `auto` |
| 입력 | HEVC MP4 · 1080×810 · 28.52초 |
| 출력 | H.264/AAC MP4 · 1080×1920 · 21.01초 · 6컷 · 자막 카드 45개 |
| 표본 | 새 프로젝트 1회 · 컷과 자막 요청 각 1회 · 재시도 0회 |
| 검증 | 저장된 MP4 전체 디코딩과 자막 프레임 확인 |

| 단계 | 소요 시간 | Claude Code 비용 표시 |
| --- | ---: | ---: |
| 프로젝트 생성과 프레임 추출 | 1.35초 | 외부 호출 없음 |
| 컷 선택과 편집 타임라인 구성 | 31.33초 | $0.1917 |
| 자막 생성과 카드 적용 | 47.27초 | $0.2421 |
| 최종 MP4 렌더링과 저장 | 11.91초 | 외부 호출 없음 |
| **합계** | **91.85초** | **$0.4338** |

컷 선택은 31.24초, 편집 타임라인 구성은 0.08초였습니다. 두 AI CLI 실행에 걸린 시간은 합계 76.88초로, 전체의 약 84%였습니다. 구간 선택과 자막 생성은 연결 상태와 모델 응답에 따라 달라질 수 있습니다.

시간은 프로젝트 생성부터 FilmCraft가 MP4 파일을 저장할 때까지의 경과 시간입니다. 설치·로그인·브라우저에서 버튼을 누르는 시간·별도 내레이션은 측정 범위에서 제외했습니다. Claude Code의 `total_cost_usd` 값은 실행별 비용 지표입니다. 이 실행에는 구독 계정으로 연결했으며, 실제 추가 청구액은 확인하지 않았습니다. [Claude Code 사용량 안내](https://code.claude.com/docs/en/costs)

## 재현

[소스 실행 안내](../README.ko.md#소스에서-실행하기-macos)대로 환경을 준비하고 Claude Code에 로그인하세요. 위 표는 치와와 원본에 대한 결과입니다. 같은 흐름을 체험하려면 본인 로블록스 플레이 영상의 경로를 지정하세요. 영상의 길이와 내용에 따라 시간·비용·출력이 달라집니다.

```sh
export SCENEIT_WORK="$(mktemp -d)"
clip="/absolute/path/to/gameplay.mp4"
/usr/bin/time -p .venv/bin/python -m sceneit_fc.run all benchmark \
  --video "$clip" --preset roblox_en --model sonnet \
  --situation "Roblox gameplay with a small dog character."
```

결과 파일은 `$SCENEIT_WORK/benchmark/final.mp4`입니다. 단계별 시간을 비교할 때는 다른 빈 작업 폴더에서 같은 옵션으로 `new`를 실행한 뒤 `prep → plan → cut → subs → render` 순으로 실행하고 각 명령의 `real` 시간을 적습니다. 위 표의 단계별 값은 한 프로세스 안에서 측정했으므로 명령별 Python 시작 시간은 포함하지 않습니다. 비용을 비교하려면 각 실행의 프로젝트 `cost`를 확인하고, 모델 호출 수와 재시도 여부도 함께 기록하세요.
