"""서버 구성별 월 비용 계산이에요. 단가는 같은 폴더의 aws_rate.json에서 읽어요. 실행: python3 cost.py"""
import json
from pathlib import Path

rows = [r for part in json.loads((Path(__file__).parent / "aws_rate.json").read_text()) for r in part["rows"]]
hour = {r["Instance Type"]: float(r["PricePerUnit"]) for r in rows if r.get("serviceCode") == "AmazonEC2" and r.get("Instance Type")}
gp3 = next(float(r["PricePerUnit"]) for r in rows if "General Purpose (gp3)" in r["PriceDescription"])
MONTH, DAYS = 730, 730 / 24
base, gpu, node, big = hour["m7i.xlarge"], hour["g4dn.xlarge"], hour["m7i.xlarge"], hour["c7i.2xlarge"]
gpu_disk, node_disk = gp3 * 75, gp3 * 40
off = base * MONTH + gpu_disk + node_disk           # 기본 서버만 켜고 둘 다 꺼 둔 달
KEEP_HOURS = 10 * 22                                # 추가 서버를 켜 두는 평일 08:30~18:30, 한 달 22일
idle = off + KEEP_HOURS * node                      # ⑥ 고른 구성: 평일 낮에는 추가 서버도 켜 둔 달
BURST_MINUTES = 5                                   # 500장 몰림 한 번에 GPU 서버가 켜져 있는 시간

DEPLOY_MINUTES = 12                                 # 배포 한 번에 추가 서버가 켜져 있는 시간(이미지 만들기 + 한가하면 끄기까지 10분)


def on_demand(gpu_hours=0.0, node_hours=0.0):
    """GPU 서버와, 평일 낮 말고 추가 서버를 하루에 더 켠 시간을 받아 ⑥의 한 달 값을 내요."""
    return idle + DAYS * (gpu_hours * gpu + node_hours * node)


if __name__ == "__main__":
    print(f"① c7i.2xlarge 한 대 {big * MONTH:.2f} / 두 배 크기(c7i.4xlarge) {hour['c7i.4xlarge'] * MONTH:.2f}")
    print(f"② c7i.2xlarge + 몰릴 때만 GPU {big * MONTH + gpu_disk:.2f}")
    print(f"③ m7i.xlarge 한 대 {base * MONTH:.2f}")
    print(f"④ m7i.xlarge + 몰릴 때만 GPU {base * MONTH + gpu_disk:.2f}")
    print(f"⑤ m7i.xlarge + GPU 늘 켬 {(base + gpu) * MONTH + gpu_disk:.2f}")
    print(f"⑥ 고른 구성 {idle:.2f} (추가 서버 평일 낮 {KEEP_HOURS * node:.2f}, GPU 디스크 {gpu_disk:.2f}, 추가 서버 디스크 {node_disk:.2f}, 평일 낮에도 꺼 두면 {off:.2f})")
    gap = big * MONTH - idle
    print(f"⑥이 ①과 같아지는 GPU 시간: 한 달 {gap / gpu:.1f}시간, 하루 {gap / gpu / DAYS:.1f}시간")
    for n in (1, 5, 10):
        print(f"사진 몰림 하루 {n}번: GPU {n * BURST_MINUTES}분, 한 달 {on_demand(n * BURST_MINUTES / 60):.2f}")
    print(f"GPU 하루 1시간 {on_demand(1):.2f}, 상한 4시간 {on_demand(4):.2f}")
    print(f"추가 서버 하루 1시간 {DAYS * node:.2f}, 상한 4시간 {4 * DAYS * node:.2f}")
    print(f"배포 하루 5번: 추가 서버 {5 * DEPLOY_MINUTES}분, 한 달 {DAYS * 5 * DEPLOY_MINUTES / 60 * node:.2f}")
    print(f"원 10곳(몰림 10번 + 추가 서버 2시간) {on_demand(10 * BURST_MINUTES / 60, 2):.2f}")
    print(f"둘 다 매일 상한 4시간 {on_demand(4, 4):.2f}")
