# 햇님반 사진을 만든 문장

모두 AI로 만든 가상 아이예요. 실제 원아가 아니에요. 장면 하나하나의 실제 문장은 [사진 목록](../../../../fixtures/virtual_photos/sun/manifest.json)의 `prompt`에 그대로 있어요. 여기는 틀과 고른 규칙만 적어요.

## 1. 기준 정면 19장 (코덱스 내장 이미지 생성, 정사각형, 참조 없음)

```
Head-and-shoulders portrait of one 5-year-old Korean kindergarten {boy|girl}: {외형}. Facing the camera, face fully visible and in sharp focus, gentle natural expression, plain warm-yellow classroom wall behind. An ordinary-looking real-life child, not a child model and not idealized or beautified: natural asymmetry, unretouched skin with small blemishes, everyday unposed look. Make this child's facial features clearly different from a typical cute stock-photo child. Realistic candid smartphone photo, natural soft window light, true-to-life colors, slight phone-camera grain. Fictional AI-generated child for a kindergarten app demo (not a real person). Fully clothed in everyday casual clothes. No text, no watermark, no logos.
```

`{외형}`은 아이마다 아래 표예요. 별빛반(11/24)과 같은 틀에 `An ordinary-looking real-life child …`로 시작하는 두 문장(모델처럼 꾸미지 않은 평범한 얼굴)만 더했어요.

| 아이 | 이름 | 외형 |
| --- | --- | --- |
| H5-01 | 도윤 | boy, long narrow face, single eyelids with narrow eyes, thick straight eyebrows, buzz cut, ears that stick out, one upper front baby tooth missing |
| H5-02 | 서아 | girl, wide square jaw, large double-eyelid eyes, small flat nose, bowl-cut bob, a small mole under the right eye |
| H5-03 | 준호 | boy, chubby round face with a soft double chin, small hooded eyes, sun-tanned skin, short spiky hair |
| H5-04 | 하린 | girl, thin oval face, round brown-framed glasses, thin lips, freckles across the nose, long straight hair in one ponytail |
| H5-05 | 지훈 | boy, Korean-Vietnamese, warm medium-brown skin, broad nose, large dark round eyes with double eyelids, full lips, short wavy black hair |
| H5-06 | 유나 | girl, Korean-Filipino, tan skin, wide face with high cheekbones, deep dimples, thick wavy shoulder-length hair |
| H5-07 | 시우 | boy, pale skin, heavy-lidded sleepy-looking eyes, long thin nose, small mouth, dry chapped skin around the lips, neat side-parted hair |
| H5-08 | 리아 | girl, Korean-Russian, fair skin, light brown hair in a long braid, light hazel eyes, narrow nose |
| H5-09 | 건우 | boy, large head with a high forehead, widely spaced eyes, flat broad nose bridge, small chin, very short hair |
| H5-10 | 예린 | girl, round face, very short boyish haircut, small eyes, big new adult front teeth that look a little too large for her face |
| H5-11 | 현우 | boy, thin face, thick black rectangular glasses, crooked teeth, bowl cut |
| H5-12 | 지유 | girl, plump cheeks, small single-eyelid eyes, low nose bridge, a light brown birthmark patch on the forehead, two hair buns |
| H5-13 | 태오 | boy, angular face with a pointed chin, deep-set eyes, thick dark eyebrows that nearly meet, slightly dark skin, buzz cut |
| H5-14 | 수아 | girl, long face, downturned droopy eyes, wide mouth, big grin showing missing lower baby teeth, straight bangs |
| H5-15 | 은호 | boy, chubby wide face, ears that stick out, small button nose, rosy wind-chapped cheeks, curly permed hair |
| H5-16 | 채원 | girl, slim face, narrow upturned eyes, high nose bridge, thin eyebrows, short bob tucked behind the ears |
| H5-17 | 로운 | boy, small face, big round eyes, a small scar that leaves a gap in the left eyebrow, short hair with a cowlick |
| H5-18 | 다인 | girl, heart-shaped face, thick eyebrows, wide-set eyes, a gap between the front teeth, slightly tanned, wavy hair in low pigtails |
| H5-19 | 준서 | boy, oval very thin face, small eyes with epicanthic folds, prominent front teeth, a mole on the left cheek, buzz cut |

## 2. 옆얼굴 기준 19장 (시드림 5.5, 1k, 1:1, 참조 = 그 아이 정면)

```
Head-and-shoulders photo of the same 5-year-old Korean child as the reference photo, turned about 30 degrees to the side, face clearly visible, plain warm-yellow classroom wall behind. Keep every child's face and hairstyle exactly the same as in their reference photo; clothes may differ. Show exactly these children and no other children. Realistic candid smartphone photo taken by the kindergarten teacher, natural soft light, true-to-life colors, slight phone-camera grain. Fictional AI-generated children for a kindergarten app demo (not real people). Everyone fully clothed in everyday casual clothes. No text, no watermark, no logos.
```

## 3. 장면 (시드림 5.5, 1k, 혼자 2:3·그 밖 3:2, 참조 = 나오는 아이들 정면)

```
{N 5-year-old Korean children} {활동} {장소}, {every face visible (4명 이상이면 and not overlapping) | 혼자면 photographed from 1-2 meters at child eye level, face visible}. reference photo 1 is {이름}; ... Keep every child's face and hairstyle exactly the same as in their reference photo; clothes may differ. Show exactly these children and no other children. Realistic candid smartphone photo taken by the kindergarten teacher, natural soft light, true-to-life colors, slight phone-camera grain. Fictional AI-generated children for a kindergarten app demo (not real people). Everyone fully clothed in everyday casual clothes. No text, no watermark, no logos.
```

- 장소 기본값: `in the sunny classroom with warm yellow walls of a Korean kindergarten`. 바깥 활동은 텃밭·놀이터·강당 등 활동에 적은 곳.
- 혼자: 아이마다 아래 활동 중 4개(씨앗 0).
- 2~3명 40장(2명 28·3명 12), 4~5명 14장(4명 7·5명 7): 햇님반 20명(바다 포함) 중 무작위, 아래 활동 중 하나.
- 같은 원 마당·강당 8장: 햇님반 2명 + 별빛반 1명(`and 1 4-year-old Korean child from another class`).
- 별빛반과 같이 혼자 사진은 4장씩 만들었고, 그중 얼굴이 하나만 잡힌 것을 선생님 확인 사진으로 썼어요.

| 묶음 | 활동 |
| --- | --- |
| 혼자 | writing their name with a thick pencil at a small table · doing a jigsaw puzzle on the floor · watering lettuce in the kindergarten vegetable garden · holding up a crayon drawing of their family · shaping animals out of play clay · reading a picture book on a floor cushion · eating lunch with chopsticks from a tray of rice, soup and side dishes · coming down the slide at the kindergarten playground · jumping rope in the kindergarten yard · building a house with plastic building bricks · looking at a leaf through a magnifying glass · brushing teeth at a low sink after lunch · tying shoelaces by the cubbies · playing a xylophone during music time · painting with watercolors at an easel · counting colorful counters into cups at a math table · folding origami paper · feeding fish in a classroom fish tank · stretching during morning exercise · digging in the sandbox with a small shovel · sorting picture cards on a rug · planting a seed in a small pot |
| 2~5명 | mixing colored water in clear cups for a science experiment · playing a number card game at a table · planting seedlings together · having snack time at a round table · building a tall block tower together · dancing · drawing a big neighborhood map on paper on the floor · sitting on a bench · reading a picture book together on cushions · making rice balls with plastic gloves at a table · singing with small instruments during music time · playing a board game on the floor |
| 같은 원 마당·강당 | playing together · waiting in line for the slide · watching a puppet show · digging in the sandbox |

## 4. 방향 사진 190장

[방향 생성 측정의 문장](../../2026-12-14_얼굴_방향_생성/prompts.md)과 같은 10방향 문장에 햇님반 정면을 참조로 넣었어요.
