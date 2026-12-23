"""서버 구성별 월 비용 계산이에요. 단가는 같은 폴더의 aws_rate.json에서 읽어요. 실행: python3 cost.py"""
import json
from pathlib import Path

rows = [r for part in json.loads((Path(__file__).parent / "aws_rate.json").read_text()) for r in part["rows"]]
hour = {r["Instance Type"]: float(r["PricePerUnit"]) for r in rows if r.get("serviceCode") == "AmazonEC2" and r.get("Instance Type")}
gp3 = next(float(r["PricePerUnit"]) for r in rows if "General Purpose (gp3)" in r["PriceDescription"])
MONTH, DAYS = 730, 730 / 24
base, gpu, node, big = hour["m7i.xlarge"], hour["g4dn.xlarge"], hour["m7i.xlarge"], hour["c7i.2xlarge"]
GPUS = 2                                            # 꺼 두었다가 한꺼번에 켜는 GPU 서버 대수
gpu_disk, node_disk = gp3 * 75 * GPUS, gp3 * 40
snapshot = next(float(r["PricePerUnit"]) for r in rows if "snapshot data stored" in r["PriceDescription"])
backup = snapshot * (40 + 9.7 * 7)                  # 매일 찍는 디스크 스냅샷 7일치(어림): 첫 장 40GB + 하루에 바뀐 9.7GB × 7
idle = base * MONTH + gpu_disk + node_disk          # ⑥ 고른 구성: 기본 서버만 켜고 둘 다 꺼 둔 달(서버와 디스크)
KEEP_HOURS = 10 * 22                                # 추가 서버를 평일 08:30~18:30에 켜 두기로 할 때, 한 달 22일
BURST_MINUTES = 13                                  # 500장 몰림 한 번에 GPU 서버 두 대가 켜져 있는 시간의 합(둘 다 1분쯤 일하고, 한 대는 3분·마지막 한 대는 8분 뒤에 꺼요)
BURST_NODE_MINUTES = 12                             # 같은 몰림에 추가 서버가 켜져 있는 시간(1분 반쯤 바쁘고, 한가하면 끄기까지 10분)
DEPLOY_MINUTES = (10, 35)                           # 배포 한 번에 추가 서버가 켜져 있는 시간의 폭


def on_demand(gpu_hours=0.0, node_hours=0.0):
    """GPU 서버(두 대면 더한 시간)와 추가 서버를 하루에 켠 시간을 받아, 매일 백업까지 더한 ⑥의 한 달 값을 내요."""
    return idle + backup + DAYS * (gpu_hours * gpu + node_hours * node)


if __name__ == "__main__":
    print(f"① c7i.2xlarge 한 대 {big * MONTH:.2f} / 두 배 크기(c7i.4xlarge) {hour['c7i.4xlarge'] * MONTH:.2f}")
    print(f"② c7i.2xlarge + 몰릴 때만 GPU 두 대 {big * MONTH + gpu_disk:.2f}")
    print(f"③ m7i.xlarge 한 대 {base * MONTH:.2f}")
    print(f"④ m7i.xlarge + 몰릴 때만 GPU 두 대 {base * MONTH + gpu_disk:.2f}")
    print(f"⑤ m7i.xlarge + GPU 한 대 늘 켬 {(base + gpu) * MONTH + gpu_disk / GPUS:.2f}")
    print(f"⑥ 고른 구성 {idle:.2f} (GPU 두 대 디스크 {gpu_disk:.2f}, 추가 서버 디스크 {node_disk:.2f})")
    print(f"매일 백업 {backup:.2f}, 백업까지 더한 ⑥ {on_demand():.2f}")
    print(f"⑥에서 추가 서버를 평일 낮에 켜 두면 {on_demand() + KEEP_HOURS * node:.2f} (평일 낮 {KEEP_HOURS * node:.2f})")
    gap = big * MONTH - on_demand()
    print(f"⑥이 ①과 같아지는 GPU 시간: 한 달 {gap / gpu:.1f}시간, 하루 {gap / gpu / DAYS:.1f}시간")
    for n in (1, 5, 10):
        print(f"사진 몰림 하루 {n}번: GPU {n * BURST_MINUTES}분, 추가 서버 {n * BURST_NODE_MINUTES}분, 한 달 {on_demand(n * BURST_MINUTES / 60, n * BURST_NODE_MINUTES / 60):.2f}")
    print(f"GPU 하루 1시간 {on_demand(1):.2f}, 상한 4시간 {on_demand(4):.2f}")
    print(f"추가 서버 하루 1시간 {DAYS * node:.2f}, 상한 4시간 {4 * DAYS * node:.2f}")
    print("배포 한 번 / 매일 한 번씩 한 달:", *(f"{m}분 {m / 60 * node:.2f} / {DAYS * m / 60 * node:.2f}" for m in DEPLOY_MINUTES))
    print(f"둘 다 매일 상한 4시간 {on_demand(4, 4):.2f}")
