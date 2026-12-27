# 0001. 스키마 완화 방식: libcst codemod 대신 런타임 기본 클래스 훅

- 상태: 채택됨 (2026-12-27)
- 대상: `instagrapi/types.py`의 API 응답 스키마

## 배경

upstream instagrapi는 Instagram API 응답을 pydantic 모델로 엄격하게 검증합니다.
응답에 필드가 빠지거나 값의 형식이 달라지면 `ValidationError`가 나서 호출 전체가 실패합니다.
의존 프로젝트가 쓰는 필드가 응답에 다 있어도 마찬가지입니다.
이 fork의 목적은 이렇게 불필요하게 나는 스키마 오류를 없애는 것입니다.

## 기존 방식 (채택하지 않음): libcst codemod

### 내용
upstream `master`에 merge가 생길 때마다 다음을 수행합니다.

1. upstream 변경 사항을 가져옵니다.
2. libcst로 `instagrapi/types.py`를 파싱해, 모든 모델 필드의 타입을 `Optional[...]`로 감싸고 기본값을 `None`으로 바꿉니다.
   - 예: `username: str` → `username: Optional[str] = None`
3. 변환한 코드를 이 저장소에 커밋해 반영합니다.

### 채택하지 않은 이유
1. **값 형식 오류는 막지 못합니다.**
   `Optional`은 값이 없거나 `None`인 경우만 허용합니다.
   pydantic 2.12.5로 실험해 보니 `Optional[HttpUrl]`에 `""`를 넣으면 `url_parsing` 오류가, `Optional[int]`에 `"abc"`를 넣으면 `int_parsing` 오류가 그대로 났습니다.
   `types.py`에는 `HttpUrl`/`FilePath`를 쓰는 곳이 31곳 있습니다.
2. **codemod가 복잡하고, upstream을 따라 계속 고쳐야 합니다.**
   모델 72개, 필수 필드 약 278개에 `List[...]`, `Union`, 기본값이 있는 필드, `field_validator`까지 섞여 있습니다.
   upstream이 새로운 문법이나 패턴을 쓰기 시작하면 codemod도 같이 고쳐야 합니다.
3. **upstream 동기화 때 충돌이 반복됩니다.**
   변환 결과를 커밋하면 upstream 필드 정의와 같은 줄을 바꾸게 됩니다.
   그래서 upstream이 그 필드를 건드릴 때마다 merge 충돌이 납니다.
   충돌을 피하려면 매번 upstream 원본에서 다시 변환해 rebase나 재생성을 해야 해서 파이프라인이 무거워집니다.

## 채택한 방식: 런타임 기본 클래스 훅

`types.py`의 모든 모델은 `TypesBaseModel`을 상속합니다.
그래서 `TypesBaseModel`이 `instagrapi/relaxed.py`의 `RelaxedBaseModel`을 상속하게 했습니다.
`RelaxedBaseModel.__init_subclass__`는 하위 클래스가 만들어질 때, pydantic이 필드를 수집하기 전에 실행됩니다.
여기서 클래스의 annotation과 기본값을 다음과 같이 다시 씁니다.

- **필드 누락:** 필수 필드의 타입을 `Optional[...]`로 감싸고 기본값을 `None`으로 둡니다. 필드가 없으면 `None`이 됩니다.
  `Field(alias=...)`처럼 기본값 없는 `Field()`는 annotation의 `Annotated` metadata로 옮겨서 alias 같은 설정을 유지합니다.
- **값 형식 오류:** 모든 필드에 `WrapValidator`를 붙입니다. 검증에 실패한 값은 그 필드의 대체값으로 바꾸고, `instagrapi.relaxed` logger에 WARNING으로 기록합니다.
  - 대체값은 upstream의 `default`나 `default_factory()`이고, 없으면 `None`입니다. 그래서 `bio_links: List[...] = []`는 잘못된 값이 와도 list로 남습니다.
  - 로그에는 응답 원본 값을 넣지 않습니다(`include_input=False`). 개인정보가 로그로 나가지 않게 하기 위해서입니다.
- **upstream `@field_validator`:** pydantic은 decorator validator를 annotation metadata 바깥에서 실행하므로 `WrapValidator`가 그 오류를 잡지 못합니다.
  그래서 classmethod field validator를 `ValidationInfo`를 항상 받는 함수로 감쌉니다. 오류가 나면 해당 필드의 대체값을 돌려줍니다.
- **`Annotated[X, Field(...)]`:** metadata를 꺼내 top level로 올립니다. `Optional[...]` 안쪽에 남은 `Field()`는 pydantic이 무시해서 alias 같은 설정이 사라지기 때문입니다.
- **`Union[Model, dict]`:** 완화된 model은 어떤 dict든 받아들이게 됩니다. 그래서 전에 `dict` 쪽으로 가던 값의 모르는 key가 사라집니다.
  이런 union에 쓰이는 model은 `extra="allow"`로 모르는 key를 유지합니다(예: upstream의 `clips_metadata`).
- **추적:** upstream에서 필수였던 필드가 빠지면 DEBUG 로그로 남깁니다.

식별 필드(`STRICT_FIELDS`: `pk`, `id`, `username`)는 완화하지 않습니다. 중첩 model 안에서 이 필드가 실패해도 부모 필드를 대체값으로 바꾸지 않고 오류를 그대로 냅니다.
upstream 코드가 이 필드들의 검증 오류에 기대고 있기 때문입니다.
- GraphQL 응답에 `pk`가 없으면 private API로 넘어갑니다.
- 쓸 수 없는 `pk`를 cache에 넣지 않습니다.
- `{media_pk}_{user_pk}` 같은 식별자를 만들기 전에 멈춥니다.

이 필드가 없거나 잘못된 응답은 완화해도 쓸 수 없고, 오히려 엉뚱한 요청이나 cache 오염으로 이어집니다.

pydantic이 필드를 수집한 뒤(`__pydantic_init_subclass__`)에 `FieldInfo`를 고치고 `model_rebuild`하는 방식은 처음에 시도했다가 버렸습니다.
upstream 최신 코드는 `List["Usertag"]` 같은 forward reference를 씁니다.
그런 모델은 pydantic이 나중에 원래 annotation에서 필드를 다시 수집하므로, 고친 내용이 사라졌습니다.

upstream 동작 중 그대로 두는 것:
- 필드에 값이 있으면 지금처럼 검증하고 변환합니다(`coerce_numbers_to_str` 포함).
- upstream이 정한 기본값(`biography = ""`, `bio_links = []` 등)도 그대로입니다.

### 장점
- upstream 코드 수정은 `types.py`의 두 줄(import 1줄, `TypesBaseModel`의 부모 클래스)뿐입니다.
- upstream이 필드를 추가하거나 바꾸면 import할 때 자동으로 완화되므로 필드별 변환이 필요 없습니다.
- 값 형식 오류까지 처리합니다.

### upstream 동기화: 두 줄은 libcst로 다시 적용
두 줄뿐이어도 upstream이 그 근처를 다시 포매팅하면 merge 충돌이 납니다.
실제로 2026-12-27 기준 upstream `master`(`3ca8586`, fork보다 886커밋 앞섬)를 merge해 보니 `types.py`와 `README.md`에서 충돌이 났습니다.
그래서 `.github/workflows/sync-upstream.yml`이 `scripts/sync_upstream.sh`를 실행해 다음을 합니다.

1. upstream `master`를 merge합니다.
2. 충돌이 나면 fork가 관리하는 파일만 자동으로 해결합니다.
   - `instagrapi/types.py`는 upstream 버전을 받은 뒤 `scripts/apply_relaxed_patch.py`(libcst)로 두 줄을 다시 적용합니다.
   - `README.md`는 fork 버전을 유지합니다.
   - upstream CI는 쓰지 않습니다. `.github/workflows/`에서 fork 자체 workflow를 뺀 나머지는 충돌 여부와 상관없이 삭제합니다.
     upstream CI는 fork에 없는 secret(Instagram 테스트 계정)을 필요로 하고, PyPI 배포(`publish.yml`)처럼 fork에서 실행되면 안 되는 작업도 있기 때문입니다.
     GitHub 설정에서 workflow를 끄는 방식은 upstream이 새로 추가한 workflow를 막지 못하고, 그 workflow는 push되는 순간 한 번 실행되므로 채택하지 않았습니다.
3. merge한 결과에서 `tests_relaxed.py`를 실행합니다.
4. 통과하면 `master`에 push합니다.
   다른 파일이 충돌하거나, patch를 적용할 수 없거나(`TypesBaseModel` 모양이 바뀐 경우), 테스트가 실패하면 `upstream-sync/<sha>` 브랜치로 PR을 엽니다.

따라서 `instagrapi/types.py`는 fork에서 손으로 고치지 않습니다. 동기화할 때 upstream 버전으로 덮어써지기 때문입니다.
`tests_relaxed.py`는 `instagrapi` 패키지의 모든 pydantic 모델을 찾아서 검사합니다.
`TypesBaseModel`을 상속하지 않아 완화되지 않은 모델(누락)이 있으면 테스트가 실패합니다.

### 비용과 위험
- **조용한 실패:** 오류가 나던 자리가 `None`으로 바뀝니다.
  upstream 내부 코드가 필드를 필수로 가정하면(예: `user.pk`로 다음 요청을 만드는 경우), 엉뚱한 요청이 나갈 수 있습니다.
  WARNING/DEBUG 로그로 추적합니다.
- **정적 타입 정보와 다릅니다.**
  소스 코드상 타입은 upstream 그대로(`username: str`)인데 실제 값은 `None`일 수 있습니다.
  mypy/pyright는 이 차이를 알 수 없습니다.
- **import 비용:** 스키마를 한 번 더 빌드합니다.
  측정해 보니 `import instagrapi`는 upstream 약 110–120ms, 이 fork 약 130–175ms로 차이가 작습니다.
- **pydantic의 클래스 생성 순서에 의존합니다.**
  `__init_subclass__`가 필드 수집보다 먼저 실행된다는 점에 기댑니다.
  merge한 upstream 코드에서 Python 3.13/3.14와 pydantic 2.12.5/2.14.4 조합으로 `tests_relaxed.py`가 통과하는 것을 확인했습니다.
- **upstream의 검증 의도를 무시합니다.**
  upstream regression test 중 3개가 잘못된 데이터가 거부되는지 확인합니다.
  잘못된 crosspost, owner 없는 highlight, pk 없는 story location이 그 경우입니다.
  완화하면 이 테스트들은 실패합니다. fork의 목적상 의도한 결과입니다.
  carousel resource identifier(`id`) 검사는 식별 필드를 엄격하게 유지하므로 통과합니다.

## 남은 작업
1. **extractor의 직접 key 접근.**
   `instagrapi/extractors.py`에는 `data["id"]`, `data["__typename"]` 같은 직접 key 접근이 213곳 있습니다.
   응답에 key가 없으면 pydantic 검증 전에 이곳에서 `KeyError`가 납니다.
   이 부분은 실제로 코드를 바꿔야 하므로 libcst codemod가 맞는 곳입니다.
   (`data["x"]` 읽기 → `data.get("x")`, 대입은 그대로)
2. **upstream regression test를 동기화 검증에 포함할지 결정.**
   지금 동기화는 `tests_relaxed.py`로만 검증합니다.
   upstream의 offline test(`tests/regression`)를 함께 돌리려면, 위 3개처럼 엄격함을 확인하는 테스트를 제외할 목록이 필요합니다.
