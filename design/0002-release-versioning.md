# 0002. release 버전 규칙과 배포 방식

- 상태: 채택됨 (2026-12-27)
- 관련: #11

## 결정
- **PyPI 패키지 이름:** `instagrapi-relaxed-types`. import 이름은 upstream과 같은 `instagrapi`입니다.
- **PyPI 버전:** upstream 버전 그대로입니다(`3.2.26`). fork만 고쳐 다시 낼 때는 `3.2.26.post1`처럼 post release를 씁니다.
- **git tag / GitHub Release:** `{PyPI 버전}-relaxed`(`3.2.26-relaxed`, `3.2.26.post1-relaxed`)
- **release 단위:** upstream release tag 하나에 하나씩 냅니다. 3.2.26부터 시작합니다.

## 이유
- **`{release}-relaxed`를 PyPI 버전으로 쓸 수 없습니다.**
  PyPI는 PEP 440 버전만 받는데, `3.2.26-relaxed`는 그 형식이 아닙니다.
  PEP 440에 맞는 local version(`3.2.26+relaxed`)도 PyPI는 업로드를 거부합니다.
  그래서 fork는 패키지 이름으로 구분하고, 버전은 upstream과 맞춰서 어떤 upstream release를 기반으로 했는지 바로 알 수 있게 했습니다.
  `-relaxed`는 PyPI 규칙을 받지 않는 git tag와 GitHub Release에만 씁니다.
- **upstream `master`가 아니라 release tag 단위로 냅니다.**
  `master`에는 release 사이의 아직 배포되지 않은 commit이 섞여 있습니다.
  release tag 위에 완화만 얹어야 `instagrapi-relaxed-types==X`가 정확히 "upstream `instagrapi==X` + 완화"가 됩니다.

## 방식
release commit은 upstream release tag를 부모로 하는 commit 하나입니다. `master`에는 올리지 않습니다.

1. upstream tag 위에 fork 파일(`instagrapi/relaxed.py`, 테스트, `scripts/`, `design/`, `README.md`, `README.ko.md`, fork workflow)을 `master`에서 가져옵니다.
2. `scripts/apply_relaxed_patch.py`로 `types.py`에 patch를 적용하고, upstream workflow를 지웁니다.
3. `scripts/relax_pyproject.py`가 `pyproject.toml`의 이름, 버전, 설명, URL을 바꿉니다.
   upstream author는 그대로 두고, 버전이 upstream과 다르면 실패합니다.
   `master`의 `pyproject.toml`은 upstream 그대로 두므로 동기화할 때 충돌이 생기지 않습니다.
4. 이 commit에 annotated tag `X-relaxed`를 붙이고 build합니다.

순서는 build → wheel 테스트 → PyPI 업로드 → tag push → GitHub Release입니다.
PyPI 업로드에 실패하면 tag가 남지 않으므로 다음 실행에서 다시 시도합니다.
PyPI 업로드는 성공했는데 그 뒤 단계가 실패해도, 다시 실행하면 이미 올라간 파일은 건너뜁니다(`skip-existing`).
PyPI 업로드는 trusted publishing(OIDC)으로 하므로 API 토큰을 저장하지 않습니다.

release는 `master`에서만 실행됩니다. fork 파일을 workflow가 실행된 ref에서 가져오기 때문에, 리뷰하지 않은 branch에서 실행하면 그 코드가 PyPI에 올라갈 수 있습니다.
workflow의 `if` 조건과 `pypi` environment의 deployment branch 제한을 모두 둡니다.

### 실패한 release 건너뛰기
planner는 아직 내지 않은 가장 오래된 upstream release를 고릅니다.
그래서 어떤 release가 계속 실패하면 그 뒤의 release가 모두 막힙니다.
실패 원인은 patch 적용 실패, `pyproject` 버전 불일치, 최신 fork 파일과 예전 upstream tag의 불일치 같은 것입니다.

- build나 wheel 테스트가 실패하면 `master` commit에 `{version}-relaxed-failed` 표시 tag를 붙입니다.
- 정기 실행은 표시가 있는 release를 건너뜁니다.
- 원인을 고친 뒤 `upstream_tag`를 지정해 수동으로 실행하면 표시를 무시하고 다시 시도합니다. 성공하면 표시를 지웁니다.
- PyPI 업로드, tag push, GitHub Release 단계의 실패에는 표시하지 않습니다. 일시적인 오류일 수 있어서 다음 실행에서 다시 시도합니다.

"최신 release 하나만 내기"는 중간 release가 빠지고, 건너뛸 tag를 파일로 관리하는 방식은 매번 commit이 필요해서 채택하지 않았습니다.

## 비용과 위험
- **함께 설치할 수 없습니다.** `instagrapi`와 같이 설치하면 같은 파일을 덮어씁니다.
  `instagrapi`에 의존하는 다른 라이브러리를 함께 쓰면 pip가 upstream도 설치하므로 충돌합니다.
- **fork 파일은 release 시점의 `master` 것입니다.**
  예전 upstream tag에 최신 fork 파일이 맞지 않을 수 있습니다. build한 wheel로 `tests_relaxed.py`를 돌려서 확인합니다.
- **PyPI 이름은 바꾸기 어렵습니다.** 한 번 올린 버전은 같은 번호로 다시 올릴 수 없으므로, 고쳐 낼 때는 `.postN`을 씁니다.
