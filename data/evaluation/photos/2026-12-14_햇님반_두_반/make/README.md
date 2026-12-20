# 햇님반 사진을 만든 과정 기록

[두 반 측정](../README.md)의 '어떻게 만들었나'를 다시 확인할 수 있게 남긴 원자료예요. 모두 AI로 만든 가상 아이예요.

| 파일 | 내용 |
| --- | --- |
| [prompts.md](prompts.md) | 정면·옆얼굴·장면을 만든 문장 틀, 아이 19명 외형, 활동 목록 |
| [generation_log.jsonl](generation_log.jsonl) | 시드림 시도 184번 한 줄씩: 장면, 몇 번째 시도, 통과·탈락, 찾은 얼굴 수, 아이마다 기준 정면과의 코사인 |
| [qa_calibration.py](qa_calibration.py) · [qa_calibration.txt](qa_calibration.txt) | 검사 기준 0.45를 고를 때 본 숫자와, 참고로 본 어른 단체 사진 숫자 |

- 184번 중 150번이 통과했어요. 떨어진 34번은 기준 정면과 닮음이 0.45 미만 22번, 찾은 얼굴 수가 아이 수와 다름 12번이에요. 세 번 다 떨어진 7장(4~5명 3·마당 3·2~3명 1)은 사진 목록에서 뺐어요.
- 검사 기준 0.45는 별빛반에서 Rekognition을 통과한 장면의 같은 아이 코사인 하위 5%(0.416)보다 조금 높게 잡았어요. 별빛반 장면보다 느슨하게 거르지 않으려고요. 햇님반 다른 아이끼리 정면은 평균 0.32였어요. 숫자는 `qa_calibration.txt`에 있어요.

다시 계산하려면 InsightFace의 antelopev2·buffalo_l을 준비하고 저장소 맨 위에서:

```bash
python data/evaluation/photos/2026-12-14_햇님반_두_반/make/qa_calibration.py
```
