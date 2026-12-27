# instagrapi-relaxed-types

[English](README.md) | **한국어**

[instagrapi](https://github.com/subzeroid/instagrapi)의 pydantic 스키마 검증을 느슨하게 만든 fork입니다.

- Upstream: https://github.com/subzeroid/instagrapi
- 공식 instagrapi 프로젝트가 아닙니다.

## 설치

```bash
pip install instagrapi-relaxed-types
```

- import 이름은 upstream과 같은 `instagrapi`입니다.
  의존성 목록의 `instagrapi`를 `instagrapi-relaxed-types`로 바꾸세요.
- `instagrapi`와 함께 설치하지 마세요. 같은 `instagrapi` 패키지 파일을 서로 덮어씁니다.

## 버전

upstream release마다 하나씩 냅니다.

| | 형식 | 예 |
|---|---|---|
| PyPI 버전 | upstream 버전 그대로 | `3.2.26` |
| git tag / GitHub Release | `{release}-relaxed` | `3.2.26-relaxed` |
| fork만 고쳐 다시 낸 release | `.postN` | `3.2.26.post1` / `3.2.26.post1-relaxed` |

PyPI는 PEP 440 버전만 받습니다. 그래서 PyPI 버전에는 `-relaxed`를 붙일 수 없습니다.
`instagrapi-relaxed-types==3.2.26`은 upstream `instagrapi==3.2.26`에 완화를 적용한 것입니다.

## 배경

instagrapi는 Instagram Private API 응답을 `instagrapi/types.py`에 정의된 pydantic 모델로 검증합니다.
이 검증이 매우 엄격해서, Instagram이 API를 바꿔 응답에 일부 필드가 빠지거나 값의 형식이 달라지면 `ValidationError`가 발생합니다.

instagrapi에 의존하는 프로젝트는 응답에 자신이 쓰는 필드만 있으면 기능상 문제가 없습니다.
그런데도 스키마 오류 때문에 호출 전체가 실패합니다.
upstream이 Instagram API 변경을 빠르게 따라가면 해결되는 문제지만 현실적인 제약이 있습니다.
이 fork는 upstream의 대응을 기다리지 않고 이 문제를 해결하기 위해 만들었습니다.

## 방식

모든 응답 모델이 상속하는 `TypesBaseModel`에 런타임 훅을 붙였습니다(`instagrapi/relaxed.py`).
모델 클래스가 만들어질 때 다음과 같이 바뀝니다.

- **필드 누락:** 필수 필드는 모두 `Optional`(기본값 `None`)이 됩니다. 응답에 필드가 없으면 오류 대신 `None`이 들어갑니다.
- **값 형식 오류:** 형식이 맞지 않는 값(예: `HttpUrl` 필드에 `""`)은 그 필드의 대체값으로 바뀌고, `instagrapi.relaxed` logger에 WARNING으로 기록됩니다.
  - 대체값은 upstream 기본값이 있으면 그 값(`bio_links`는 `[]`), 없으면 `None`입니다.
  - upstream `@field_validator`가 거부한 값도 같은 규칙을 따릅니다.
  - 로그에는 필드 이름과 오류 종류만 남고, 응답 원본 값은 남지 않습니다.
- **식별 필드는 그대로:** `pk`, `id`, `username`은 upstream처럼 엄격하게 검증합니다. 중첩 model 안에 있어도 같습니다.
  upstream 코드가 이 필드들의 검증 오류를 보고 다른 endpoint로 넘어가거나, 쓸 수 없는 식별자로 cache나 요청을 만들지 않기 때문입니다.
- **값이 정상일 때:** 지금처럼 검증하고 변환하며, upstream이 정한 기본값도 그대로입니다.

upstream 코드 수정은 `instagrapi/types.py`의 두 줄뿐입니다(import 1줄, `TypesBaseModel`의 부모 클래스).
upstream이 추가하거나 바꾼 필드도 자동으로 완화됩니다.
처음 계획했던 libcst codemod 방식과 이 방식을 고른 이유는 [design/0001-schema-relaxation-approach.md](https://github.com/hyeonseungkang/instagrapi-relaxed-types/blob/master/design/0001-schema-relaxation-approach.md)에 정리했습니다.

```python
from instagrapi.types import User

User(pk="1", username="u")  # upstream: ValidationError (full_name 등 누락) / 이 fork: full_name=None, ...
User(pk="1")                # 둘 다 ValidationError: username은 식별 필드
```

## upstream 동기화

`.github/workflows/sync-upstream.yml`이 6시간마다(수동 실행도 가능) upstream `master`를 확인합니다.

1. `scripts/sync_upstream.sh`가 upstream을 merge합니다.
   - `instagrapi/types.py`가 충돌하면 upstream 버전을 받은 뒤, `scripts/apply_relaxed_patch.py`(libcst)로 두 줄을 다시 적용합니다.
   - `README.md`가 충돌하면 fork 버전을 유지합니다.
   - upstream CI는 이 fork에서 쓰지 않습니다. `.github/workflows/`에서 fork 자체 workflow(`relaxed-tests.yml`, `sync-upstream.yml`, `release.yml`)를 뺀 나머지는 merge할 때 모두 삭제합니다. upstream이 새로 추가한 workflow(예: PyPI 배포용 `publish.yml`)도 삭제 대상입니다.
2. `tests_relaxed.py`가 통과하면 `master`에 push합니다.
3. 다른 파일이 충돌하거나, patch를 적용할 수 없거나, 테스트가 실패하면 `upstream-sync/<sha>` 브랜치로 PR을 엽니다. 이 브랜치에서도 upstream workflow는 지우고, 이미 검토를 기다리는 브랜치는 덮어쓰지 않습니다.

`instagrapi/types.py`는 손으로 고치지 마세요. 동기화할 때 upstream 버전으로 덮어써집니다.

설정:
- **`SYNC_TOKEN` secret:** Settings → Secrets and variables → Actions → **Secrets** 탭 → "New repository secret"에서 이름을 `SYNC_TOKEN`으로 등록합니다(Variables 탭이 아닙니다).
  값은 이 저장소에만 접근하는 fine-grained PAT이고, Contents, Pull requests, Workflows 읽기/쓰기 권한이 필요합니다.
  merge하는 upstream 커밋에 `.github/workflows` 변경이 들어 있어서, 기본 `GITHUB_TOKEN`으로는 push가 거부되기 때문입니다.
  PAT은 만료일이 있으니 만료 전에 갱신해야 합니다.
- **`SYNC_TOKEN` 없이 쓸 때:** Settings → Actions → General에서 "Allow GitHub Actions to create and approve pull requests"를 켜야 PR 단계가 동작합니다.
- **fork의 schedule:** fork에서는 schedule workflow가 기본으로 꺼져 있을 수 있습니다. Actions 탭에서 "Sync upstream"이 켜져 있는지 확인하세요.

로컬에서 실행하려면:

```bash
git fetch https://github.com/subzeroid/instagrapi.git master
scripts/sync_upstream.sh FETCH_HEAD   # libcst 필요
```

## release

`.github/workflows/release.yml`이 6시간마다(수동 실행도 가능) upstream release tag를 확인합니다.
3.2.26 이후 release 중 아직 `{release}-relaxed` tag가 없는 가장 오래된 것을 냅니다.

1. **release commit 만들기** (`scripts/build_release.sh`): upstream release tag 위에 다음을 적용한 commit을 하나 만들고 tag를 붙입니다.
   - fork 파일
   - `types.py` patch
   - upstream workflow 삭제
   - `pyproject.toml`의 이름과 버전 변경. 이 변경은 release commit에만 있고, `master`의 `pyproject.toml`은 upstream 그대로입니다.
2. **검증:** build한 wheel을 설치해 테스트합니다.
3. **PyPI 업로드:** trusted publishing으로 올립니다.
4. **tag push와 GitHub Release:** tag를 push하고 GitHub Release(wheel, sdist 첨부)를 만듭니다.

fork만 고쳐 다시 내려면 Actions → Release → Run workflow에서 `upstream_tag`(예: `3.2.26`)와 `post`(예: `1`)를 넣습니다.
release는 `master`에서만 실행됩니다. 다른 branch에서 실행하면 아무것도 하지 않습니다.

build나 wheel 테스트가 실패하면, `master`에 `{version}-relaxed-failed` 표시 tag를 붙입니다.
- 정기 실행은 이 tag가 붙은 release를 건너뛰고 다음 release로 넘어갑니다. 그래서 release할 수 없는 upstream tag 하나가 뒤의 release를 막지 않습니다.
- 원인을 고친 뒤 Run workflow에서 `upstream_tag`를 지정해 다시 내면 됩니다. 성공하면 표시 tag는 지워집니다.
- PyPI나 GitHub 오류처럼 일시적일 수 있는 실패에는 표시하지 않으므로, 다음 정기 실행에서 다시 시도합니다.

설정:
- **PyPI pending publisher:** https://pypi.org/manage/account/publishing/ 에서 다음 값으로 등록합니다.
  - project: `instagrapi-relaxed-types`
  - owner: `hyeonseungkang`
  - repository: `instagrapi-relaxed-types`
  - workflow: `release.yml`
  - environment: `pypi`
- **`pypi` environment:** Settings → Environments → `pypi`의 Deployment branches를 `master`로 제한합니다.
- **`SYNC_TOKEN`:** 동기화와 같은 secret을 씁니다. tag의 이력에 upstream workflow 변경이 들어 있어서, push할 때 Workflows 권한이 필요합니다.

## 테스트

Instagram 계정 없이 실행할 수 있습니다.

```bash
pytest tests_relaxed.py tests_release.py
python scripts/apply_relaxed_patch.py --check   # types.py patch 적용 여부
```

`tests_relaxed.py`는 `instagrapi` 패키지의 모든 pydantic 모델을 찾아서 검사합니다.
`TypesBaseModel`을 상속하지 않아 완화되지 않은 모델이 있으면 실패합니다.
`tests_release.py`는 release 대상 선택과 `pyproject.toml` 변경을 검사합니다.

## 한계

- `instagrapi/extractors.py`의 직접 key 접근(`data["id"]` 등)은 아직 그대로입니다. 응답에 key가 없으면 여기서 `KeyError`가 날 수 있습니다.
- upstream이 의도적으로 거부하던 잘못된 데이터도 이제 받아들입니다(대체값인 `None`이나 upstream 기본값으로 채워짐). 잘못된 값은 `instagrapi.relaxed` logger에 WARNING으로 남습니다.

## 라이선스

upstream과 같이 [MIT License](LICENSE)를 따릅니다.
