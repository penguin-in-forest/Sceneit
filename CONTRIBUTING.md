# Sceneit 기여 안내

[English](CONTRIBUTING.en.md)

## 문제를 재현할 수 있게 알려주기

[GitHub Issues](https://github.com/penguin-in-forest/Sceneit/issues)에서 먼저 같은 문제가 있는지 찾아보세요. 새 이슈에는 다음 내용을 적어 주세요.

- Sceneit 릴리스 또는 커밋, 운영체제와 칩 종류
- 사용한 프리셋·모델과 원본 영상의 길이·해상도
- 마지막으로 성공한 단계, 문제를 다시 볼 수 있는 순서, 기대한 결과와 실제 오류 메시지

재현 영상이나 로그를 첨부한다면 공개 가능한 자료를 사용하고 API 키와 계정 정보를 가려 주세요. 편집 결과 피드백에는 문제가 눈에 띄는 결과 영상의 시각을 함께 적어 주세요.

## 수정 검증하기

[소스에서 실행하는 방법](README.ko.md#소스에서-실행하기-macos)대로 개발 환경을 준비한 뒤, 저장소 루트에서 테스트를 실행하세요.

```sh
.venv/bin/python -m unittest discover -s tests
```

편집이나 렌더링을 수정했다면, 샘플 하나를 MP4로 저장한 결과도 PR에 적어 주세요. 속도를 비교할 때는 같은 원본·프리셋·장비에서 [벤치마크](docs/benchmark.md)의 단계별 측정 기준을 사용하세요.
