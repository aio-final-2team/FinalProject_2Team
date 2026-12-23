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
backup = snapshot * (40 + 9.7 * 6)                  # 매일 찍는 디스크 스냅샷 일곱 장(어림): 첫 장 40GB + 그 뒤 여섯 장은 하루에 바뀐 9.7GB씩
KEEP_HOURS = 10 * 22                                # 추가 서버를 평일 08:30~18:30에 켜 두는 시간, 한 달 22일
idle = base * MONTH + gpu_disk + node_disk + KEEP_HOURS * node  # ⑥ 고른 구성: 평일 낮 말고는 추가 서버도 GPU 서버도 안 켠 달(서버와 디스크)
BURST_MINUTES = 14.3                                # 500장 몰림 한 번에 GPU 서버 두 대가 켜져 있는 시간의 합(../GPU_서버_두_대/README.md의 '비용')
ip = next(float(r["PricePerUnit"]) for r in rows if "public IPv4" in r["PriceDescription"] and "In-use" in r["PriceDescription"])
alarm = 0.10                                        # CloudWatch 알람 하나
same = gp3 * 40 + ip * MONTH                        # 예전과 지금에 똑같이 드는 돈: 기본 서버의 디스크 40GB와 공인 주소
DEPLOY_MINUTES = (10, 35)                           # 배포 한 번에 추가 서버가 켜져 있는 시간의 폭


def on_demand(gpu_hours=0.0, node_hours=0.0):
    """GPU 서버(두 대면 더한 시간)와, 평일 낮 말고 추가 서버를 하루에 켠 시간을 받아, 매일 백업까지 더한 ⑥의 한 달 값을 내요."""
    return idle + backup + DAYS * (gpu_hours * gpu + node_hours * node)


def bill(gpu_hours=0.0, node_hours=0.0):
    """실제로 나갈 돈: 비교에서 뺀 돈(똑같이 드는 돈, 추가 서버의 공인 주소, 알람, 꺼 둔 예전 서버의 디스크 40GB)까지 더해요."""
    return on_demand(gpu_hours, node_hours) + same + ip * (KEEP_HOURS + DAYS * (gpu_hours + node_hours)) + alarm + gp3 * 40


def six(servers, extra_ip_hours=0):
    """여섯 방법을 실제로 나갈 돈으로 비교해요. 기본 서버의 디스크와 공인 주소, 매일 백업, 알람은 어느 방법에도 똑같이 넣어요."""
    return servers + same + backup + alarm + ip * extra_ip_hours


if __name__ == "__main__":
    print("여섯 방법, 실제로 나갈 돈:", *(f"{k} {v:.2f}" for k, v in {
        "①": six(big * MONTH), "②": six(big * MONTH + gpu_disk), "③": six(base * MONTH), "④": six(base * MONTH + gpu_disk),
        "⑤": six((base + gpu) * MONTH + gpu_disk / GPUS, MONTH), "⑥": six(idle, KEEP_HOURS)}.items()))
    print(f"단계마다 나갈 돈: 처음 서버 t3.large {0.104 * MONTH + same:.2f}, 8코어 서버 {big * MONTH + same:.2f}, 지금 {bill():.2f}, 예전 서버의 디스크를 지우면 {bill() - gp3 * 40:.2f}")
    real_gap, real_once = big * MONTH + same - bill(), BURST_MINUTES / 60 * (gpu + ip)
    print(f"나갈 돈이 8코어 서버와 같아지는 때: GPU 서버가 켜지는 일이 매일이면 {real_gap / real_once / DAYS:.1f}번, 평일만이면 {real_gap / real_once / 22:.1f}번, 한 달 {real_gap / (gpu + ip):.1f}시간 (한 번 {real_once:.3f})")
    for n in (1, 5, 10):
        print(f"GPU 서버가 켜지는 일이 매일 {n}번이면 나갈 돈 {bill(n * BURST_MINUTES / 60):.2f}")
    print(f"① c7i.2xlarge 한 대 {big * MONTH:.2f} / 두 배 크기(c7i.4xlarge) {hour['c7i.4xlarge'] * MONTH:.2f}")
    print(f"② c7i.2xlarge + 몰릴 때만 GPU 두 대 {big * MONTH + gpu_disk:.2f}")
    print(f"③ m7i.xlarge 한 대 {base * MONTH:.2f}")
    print(f"④ m7i.xlarge + 몰릴 때만 GPU 두 대 {base * MONTH + gpu_disk:.2f}")
    print(f"⑤ m7i.xlarge + GPU 한 대 늘 켬 {(base + gpu) * MONTH + gpu_disk / GPUS:.2f}")
    print(f"⑥ 고른 구성 {idle:.2f} (GPU 두 대 디스크 {gpu_disk:.2f}, 추가 서버 디스크 {node_disk:.2f}, 평일 낮 {KEEP_HOURS * node:.2f})")
    print(f"매일 백업 {backup:.2f}, 백업까지 더한 ⑥ {on_demand():.2f}")
    print(f"⑥에서 추가 서버를 바쁠 때만 켜면 {on_demand() - KEEP_HOURS * node:.2f}")
    gap = big * MONTH - on_demand()
    print(f"⑥이 ①과 같아지는 GPU 시간: 한 달 {gap / gpu:.1f}시간, 하루 {gap / gpu / DAYS:.1f}시간")
    once = BURST_MINUTES / 60 * gpu
    print(f"500장 한 번 {once:.3f}, ①과 같아지는 횟수: 한 달 {gap / once:.0f}번, 매일이면 {gap / once / DAYS:.1f}번, 평일만이면 {gap / once / 22:.1f}번")
    print(f"실제로 나갈 돈: 더 켜지 않은 달 {bill():.2f} (똑같이 드는 돈 {same:.2f}, 추가 서버 공인 주소 {ip * KEEP_HOURS:.2f}, 알람 {alarm:.2f}, 예전 서버 디스크 {gp3 * 40:.2f}), 둘 다 매일 상한 {bill(4, 4):.2f}")
    print(f"예전 구성에 똑같이 드는 돈을 더하면 {big * MONTH + same:.2f}")
    print(f"백업이 하루 내내 같은 속도로 바뀌면 {snapshot * (40 + 9.7 * 24 / 8.1 * 6):.2f}")
    photos = 0.00429 * 180 * 22  # 시험에 쓴 휴대폰 사진 한 장의 크기 4.29MB
    print(f"한 원의 사진 한 달 {photos:.2f}GB: 디스크 {photos * gp3:.2f} + 백업 {photos * snapshot:.2f} = 달마다 {photos * (gp3 + snapshot):.2f}씩 늘어요")
    for n in (1, 5, 10):
        print(f"사진 몰림 하루 {n}번: GPU {n * BURST_MINUTES:.0f}분, 한 달 {on_demand(n * BURST_MINUTES / 60):.2f}")
    print(f"GPU 하루 1시간 {on_demand(1):.2f}, 상한 4시간 {on_demand(4):.2f}")
    print(f"추가 서버 하루 1시간 {DAYS * node:.2f}, 상한 4시간 {4 * DAYS * node:.2f}")
    print("배포 한 번 / 매일 한 번씩 한 달:", *(f"{m}분 {m / 60 * node:.2f} / {DAYS * m / 60 * node:.2f}" for m in DEPLOY_MINUTES))
    print(f"둘 다 매일 상한 4시간 {on_demand(4, 4):.2f}")
