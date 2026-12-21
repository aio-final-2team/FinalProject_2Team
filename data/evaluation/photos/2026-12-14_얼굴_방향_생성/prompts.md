# 얼굴 사진을 만들 때 쓴 문장

코덱스 내장 이미지 생성(gpt-image, 참조 사진 1장)을 썼다. 가상 아이마다 `data/fixtures/virtual_photos/faces/<아이>_front.jpg`를 넣고 정사각형으로 한 장씩 만들었다. 아래 공통 문장과 표의 문장 사이에는 공백 하나를 둔다.

## 고개 방향 10개

`left`와 `right`는 사진을 보는 쪽 기준이다. `90`은 옆얼굴을 가리키는 파일 이름이고, 문장에는 약 80도로 적었다.

> Photorealistic photo of the same child as the reference photo: same face, same hair and hair accessories, same clothes. Plain light wall background, soft even light, head and shoulders, natural expression.

| 파일 이름(.png 제외) | 뒤에 붙인 문장 |
| --- | --- |
| `left90` | The child turns the head fully to the child's right so we see a clean side profile (about 80 degrees). |
| `right90` | The child turns the head fully to the child's left so we see a clean side profile (about 80 degrees). |
| `left45` | The child turns the head about 45 degrees to the child's right, looking straight ahead in that direction. |
| `right45` | The child turns the head about 45 degrees to the child's left, looking straight ahead in that direction. |
| `down` | The child looks down at a table in front of them, chin lowered, eyes looking down (about 35 degrees down). |
| `up` | The child tilts the head back and looks up at the ceiling (about 25 degrees up). |
| `left45down` | The child turns the head about 45 degrees to the child's right and looks down. |
| `right45down` | The child turns the head about 45 degrees to the child's left and looks down. |
| `left45up` | The child turns the head about 45 degrees to the child's right and looks slightly up. |
| `right45up` | The child turns the head about 45 degrees to the child's left and looks slightly up. |

C4-12의 `left90`, `right90`, `down`, `left45down`은 먼저 시험한 사진을 그대로 썼다. 이 네 장의 공통 문장은 아래와 같고, 뒤에 붙인 문장은 `left45down`만 “The child turns the head about 45 degrees to the child's right and looks slightly down.”이었다.

> Photorealistic photo of the same child as the reference photo: same face, same hair, same pink headband, same clothes. Plain light wall background, soft even light, head and shoulders, natural expression.

## 조명·거리 변형 5개

> Photorealistic candid photo of the same child as the reference photo: same face, same hair and hair accessories. Inside a kindergarten classroom.

| 파일 이름(.png 제외) | 뒤에 붙인 문장 |
| --- | --- |
| `var_front_dim` | The child faces the camera. Dim warm indoor light in the late afternoon, slight shadows on the face, upper body visible. |
| `var_left45_window` | The child turns the head about 45 degrees to the child's right. Strong side light from a window on one side of the face, upper body visible. |
| `var_right45_far` | The child turns the head about 45 degrees to the child's left. Photographed from a few meters away so the face is small in the frame, waist-up, slight motion blur. |
| `var_down_table` | The child looks down at crafts on a table, chin lowered. Flat fluorescent ceiling light, waist-up, other blurred children in the background. |
| `var_front_far` | The child faces the camera from about three meters away among blurred classmates, face small in the frame, slightly soft focus like a phone group photo. |

## 명단에 없는 아이 40명

참조 사진 없이 한 명씩 만들었다. 파이썬 난수 씨앗 7로 나이·성별·머리 모양·얼굴 특징·방향·장소를 차례로 하나씩 고른다. 씨앗은 문장 조합을 고정한다. 아래 코드는 `_bg/bg00.png`부터 `_bg/bg39.png`까지의 이름과 문장만 만든다.

```python
import random

rng = random.Random(7)
ages = ["4-year-old", "5-year-old", "6-year-old"]
kinds = ["boy", "girl"]
hairs = ["short straight black hair", "bob cut", "long hair in two pigtails", "buzz cut", "curly hair", "ponytail", "bangs and shoulder-length hair", "messy short hair"]
looks = ["round face", "slim face", "chubby cheeks", "big eyes", "small eyes", "freckles", "wears glasses", "dimples"]
views = ["facing the camera", "head turned about 45 degrees to one side", "looking slightly down", "side profile"]
places = ["plain light wall background", "inside a kindergarten classroom", "outdoor playground", "warm indoor light at home"]
JOBS = []
for i in range(40):
    p = (f"Photorealistic photo of a Korean {rng.choice(ages)} {rng.choice(kinds)} with {rng.choice(hairs)}, {rng.choice(looks)}, "
         f"{rng.choice(views)}, {rng.choice(places)}, head and shoulders, natural expression. This is a unique child, not anyone from a reference.")
    JOBS.append((f"bg{i:02d}", p))
```
