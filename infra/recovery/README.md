# 기본 서버가 죽었을 때

기본 서버에는 HTTPS 앞단, API, DB, Redis, 사진, 화상 상담이 모두 있어서 이 서버가 멈추면 서비스가 멈춰요. **먼저 1번(껐다 켜기)을 해 보고, 안 되면 2번(스냅샷으로 새 서버)으로 가요.**

| | 언제 | 시험에서 걸린 시간 | 잃는 것 |
|---|---|---|---|
| **1. 껐다 켜기** | 서버가 답하지 않을 때. AWS 장비가 고장 난 경우에도 이렇게 하면 다른 장비에서 켜져요 | 45초쯤(1회) | 없어요 |
| **2. 스냅샷으로 새 서버** | 켜지지 않거나, 켜져도 디스크가 망가졌을 때 | 4분쯤(2회) | 마지막 스냅샷 뒤의 글과 사진(매일 04:30~05:30 사이에 찍어요) |

AWS 관리 권한이 있는 컴퓨터에서, 이 저장소를 받은 폴더에서 실행해요. 서버에 접속하는 열쇠도 그 컴퓨터에 있어야 해요. 접속은 `ssh ubuntu@3.34.13.40`이에요.

```bash
export AWS_REGION=ap-northeast-2 AWS_PAGER=""
aws ec2 describe-addresses --public-ips 3.34.13.40 --query 'Addresses[0].[InstanceId,AllocationId]' --output text
BASE_ID=i-… ALLOC=eipalloc-…   # 위에 나온 값이에요. 서버가 꺼져 있어도 나와요
```

## 1. 껐다 켜기

```bash
aws ec2 stop-instances --force --instance-ids "$BASE_ID" && aws ec2 wait instance-stopped --instance-ids "$BASE_ID"
aws ec2 start-instances --instance-ids "$BASE_ID" && aws ec2 wait instance-running --instance-ids "$BASE_ID"
curl --retry 60 --retry-all-errors --retry-delay 2 -fsS https://3-34-13-40.sslip.io/health   # {"status":"ok"}가 나오면 끝이에요
```

공인 주소와 사설 주소가 그대로라 더 할 일이 없어요. 앱은 저절로 뜨고, 켜져 있던 추가 서버도 저절로 다시 붙어요. 끄기가 10분 넘게 안 끝나거나, 켠 지 2분이 지나도 답이 없으면 2번으로 가요.

## 2. 스냅샷으로 새 서버

**① 옛 서버를 확실히 꺼요.** 옛 서버가 나중에 저절로 살아나면 글이 두 서버에 나뉘어 쌓여요. **지우지는 않아요.** 디스크를 읽을 수 있으면 스냅샷 뒤의 글을 거기서 꺼낼 수 있어요. 자동 배포도 멈춰 달라고 태웅에게 말해요.

```bash
aws ec2 stop-instances --force --instance-ids "$BASE_ID" && aws ec2 wait instance-stopped --instance-ids "$BASE_ID"
```

**10분이 지나도 `stopping`이면** AWS 장비가 고장 났을 수 있어요. 다 꺼지기를 기다리지 말고, 옛 서버를 네트워크에서 떼어 낸 다음 ②로 가요. 옛 서버가 아직 돌고 있어도 손님이 들어가지 못하고, 추가 서버·GPU 서버가 옛 DB와 사진에 쓰지 못하고, 옛 서버의 스위치가 서버를 켜거나 끄지도 못해요.

```bash
aws ec2 describe-instances --instance-ids "$BASE_ID" --query 'Reservations[0].Instances[0].[VpcId,SecurityGroups[].GroupId]' --output text
VPC=vpc-…                               # 위에 나온 값이에요
export SECURITY_GROUPS="sg-… sg-…"      # 이것도요. 새 서버에 그대로 붙이니 꼭 적어 둬요
BLOCK=$(aws ec2 create-security-group --group-name "yuchion-block-$(date +%m%d%H%M)" --description "no traffic" --vpc-id "$VPC" --query GroupId --output text)
aws ec2 revoke-security-group-egress --group-id "$BLOCK" --ip-permissions 'IpProtocol=-1,IpRanges=[{CidrIp=0.0.0.0/0}]'
aws ec2 describe-security-groups --group-ids "$BLOCK" --query 'SecurityGroups[0].[IpPermissions,IpPermissionsEgress]' --output json   # [[], []]여야 해요
aws ec2 modify-instance-attribute --instance-id "$BASE_ID" --groups "$BLOCK"
```

보안그룹을 바꿔도 이미 맺은 연결은 잠시 이어질 수 있어요. 추가 서버와 GPU 서버가 켜져 있으면 `aws ec2 stop-instances`로 먼저 꺼요. `SECURITY_GROUPS`를 적은 채로 ②를 실행하면 `stopping`이어도 새 서버를 띄워요. 옛 서버에 원래 보안그룹이 하나라도 남아 있으면 멈춰요.

**② 새 서버를 띄워요.** 가장 새 스냅샷을 골라 옛 서버와 같은 크기·보안그룹·역할로 띄워요. 다른 날짜로 되살리려면 스냅샷 ID를 뒤에 붙여요.

```bash
infra/recovery/new-server.sh "$BASE_ID"
NEW_ID=i-… NEW_IP=172.… NEW_PUBLIC=…   # 마지막에 나온 세 줄이에요. NEW_IP는 사설 주소, NEW_PUBLIC은 임시 공인 주소예요
```

**③ 앱을 고치고 확인해요.** 아직 아무도 이 서버로 들어오지 않아요. 사설 주소가 바뀌어서 DB·Redis를 여는 주소 한 줄을 고쳐요. 새 디스크를 채우는 동안이라 뜨는 데 2분쯤 걸려요.

```bash
ssh ubuntu@"$NEW_PUBLIC" NEW_IP="$NEW_IP" bash -s <<'EOF'
cd ~/yuchion && sed -i "s/^GPU_LINK_IP=..*/GPU_LINK_IP=$NEW_IP/" infra/team-server/.env.server
export GIT_SHA=$(git rev-parse HEAD) DEPLOYED_AT=$(date -Iseconds)
infra/team-server/compose.sh up -d --no-build
curl --retry 60 --retry-all-errors --retry-delay 2 -fsS http://127.0.0.1:18000/health && echo
docker exec yuchion-server-db-1 sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "select count(*), max(created_at) from requests"'
EOF
```

`{"status":"ok"}`가 나오고, 마지막 문의의 시각이 스냅샷을 찍은 때보다 조금 앞이면 돼요.

**④ 공인 주소를 옮겨요.** 여기서 서비스가 다시 살아나요. 주소가 그대로라 웹과 앱은 고칠 것이 없어요.

```bash
aws ec2 associate-address --allocation-id "$ALLOC" --instance-id "$NEW_ID" --allow-reassociation
curl --retry 60 --retry-all-errors --retry-delay 2 -fsS https://3-34-13-40.sslip.io/health
```

**⑤ 추가 서버와 GPU 서버가 새 서버를 보게 해요.** 급하지 않아요. 붙이기 전에도 기본 서버가 혼자 다 해요. 새 서버의 스위치는 꺼진 채로 떠요. 옛 주소를 보는 추가 서버를 켜지 않게 하려는 거예요. 서버마다 켜서 `BASE_IP`를 고친 다음 스위치를 켜요.

```bash
ssh ubuntu@3.34.13.40 'sudo systemctl stop yuchion-node-switch yuchion-gpu-switch; cd ~/yuchion && infra/gpu-worker/share.sh publish'

# 추가 서버와 GPU 서버마다 한 번씩. IP는 그 서버의 사설 주소예요
ID=i-… IP=172.… UNIT=yuchion-node ENV=/etc/yuchion-node.env          # 추가 서버
ID=i-… IP=172.… UNIT=yuchion-gpu-worker ENV=/etc/yuchion-gpu.env     # GPU 서버
aws ec2 start-instances --instance-ids "$ID" && aws ec2 wait instance-running --instance-ids "$ID"
ssh -J ubuntu@3.34.13.40 ubuntu@"$IP" "sudo systemctl stop $UNIT; docker ps -q | xargs -r docker stop -t 60
  findmnt -rno TARGET -t nfs4 | xargs -r -n1 sudo umount -f -l
  sudo sed -i 's/^BASE_IP=.*/BASE_IP=$NEW_IP/' $ENV; sudo systemctl start $UNIT; journalctl -n 0 -fu $UNIT"   # '띄웠어요'가 나오면 Ctrl+C

ssh ubuntu@3.34.13.40 'sudo systemctl enable --now yuchion-node-switch yuchion-gpu-switch'
```

**⑥ 새 서버도 매일 찍히게 해요.** 스냅샷 이름표와 고장 알람은 새 서버로 따라오지 않아요. [배포 가이드 7-3](../DEPLOY.md)의 2번과 4번을 `BASE_ID=$NEW_ID`로 실행해요. 그다음 자동 배포를 다시 켜요. 스냅샷을 찍은 뒤에 머지된 코드는 자동 배포가 올려요.

**⑦ 스냅샷 뒤에 지운 것을 다시 지워요.** 스냅샷을 찍은 뒤에 지운 글, 내린 사진, 퇴소 처리한 아이가 다시 보여요. 원에 알리고, 옛 서버의 디스크를 읽을 수 있으면 [백업 안내의 '복원 뒤 다시 적용'](../backup/README.md)으로 다시 닫아요.

## 해 본 것과 안 해 본 것

모두 팀 서버와 같은 구성의 시험 서버에서 했어요. 걸린 시간과 원본은 [잰 값](../../Docs/Step4/T55_실행증거/자원/recovery/README.md)에 있어요.

| | |
|---|---|
| **해 봤어요** | 1번 전체(추가 서버 한 대가 붙은 채로) · 2번의 ①~⑤를 이 문서의 명령 그대로(추가 서버 한 대) · 되살린 뒤 문의·사진·카드 수와 사진 파일 내용 비교 |
| **안 해 봤어요** | 매일 자동으로 찍힌 스냅샷에서 되살리기(손으로 찍은 것으로 했어요) · ⑤를 GPU 서버에 하기 · ⑥ · ⑦ · AWS 장비가 정말로 고장 난 경우(①의 `stopping`에서 네트워크 떼기) · 새 서버의 스위치가 꺼진 채로 뜨는 것(시작을 기다리는 서비스를 같은 명령으로 끄는 것만 다른 컴퓨터에서 확인했어요) · 화상 상담이 새 서버에서 이어지는지 |
