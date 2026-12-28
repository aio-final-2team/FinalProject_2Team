# 화상 상담 방 (우리 서버 Jitsi)

담임과 보호자가 화상 상담을 할 때 들어가는 방이에요. 공개 Jitsi(meet.jit.si)를 쓰지 않고 **우리 서버에 Jitsi를 직접 띄워요**.

- **예약한 사람만 들어와요.** 방은 입장권(JWT)이 있어야 열리고 들어갈 수 있어요. 입장권은 우리 API가 그 예약의 담임과 그 아이 보호자에게만, 접속 시간(시작 10분 전 ~ 끝 30분 뒤)에만 줘요. 입장권에는 방 이름과 끝 시각이 묶여 있어서, 주소를 남에게 전달해도 다른 방에는 못 쓰고 끝나면 못 들어가요.
- **담임 로그인이 필요 없어요.** 공개 Jitsi처럼 방을 처음 여는 사람이 구글·깃허브로 로그인할 필요가 없어요. 담임 입장권이 방장(moderator)이에요.
- **앱 화면 안에 넣어도 안 끊겨요.** 공개 Jitsi의 "화면 안에 넣으면 5분 뒤 끊김" 제한이 없어요.
- **상담 영상이 외부 업체를 거치지 않아요.** 1:1 상담은 보통 두 기기가 바로 연결되고, 안 될 때만 우리 서버(영상 중계 부품)를 거쳐요. 서버 녹화는 켜지 않아요. 녹음은 담임 기기에서 해요(아래 '녹음').

## 무엇을 띄우나

[docker-jitsi-meet](https://github.com/jitsi/docker-jitsi-meet) 공식 배포판 `stable-11509-1`의 `docker-compose.yml`을 그대로 쓰고, 값만 [`env.team.example`](env.team.example)로 바꿔요. 부품은 4개예요: web(화면·주소), prosody(입장권 확인), jicofo(방 관리), jvb(영상 중계). 메모리는 합쳐서 약 1.5~2GB예요(jicofo 512MB·jvb 1GB 상한).

```bash
curl -sL https://github.com/jitsi/docker-jitsi-meet/archive/refs/tags/stable-11509-1.tar.gz | tar xz --strip-components=1
cp env.team.example .env   # 그다음 아래 '값' 표대로 채워요
mkdir -p ~/.jitsi-meet-cfg/{web,transcripts,prosody/config,prosody/prosody-plugins-custom,jicofo,jvb,jigasi,jibri,storage,tmp}
sudo chown -R 1000:1000 ~/.jitsi-meet-cfg/storage ~/.jitsi-meet-cfg/tmp   # 안 하면 prosody가 "not writable"로 멈춰요
docker compose up -d
```

## 값

| 값 | 넣을 것 | 왜 |
| --- | --- | --- |
| `PUBLIC_URL` | 화상 방 주소(https) | 화면이 쓰는 주소예요. API의 `JITSI_URL`과 같아야 해요 |
| `HTTP_PORT` | `127.0.0.1:18080` | 앞단 웹 서버(Caddy)만 들어오게 바깥에 안 열어요 |
| `DISABLE_HTTPS`·`ENABLE_LETSENCRYPT` | `1`·`0` | 인증서는 앞단 웹 서버가 맡아요 |
| `ENABLE_AUTH`·`AUTH_TYPE`·`ENABLE_GUESTS` | `1`·`jwt`·`0` | 입장권 없이는 못 들어와요 |
| `JWT_APP_ID`·`JWT_APP_SECRET` | 앱 ID·32바이트 이상 비밀값 | API의 `JITSI_APP_ID`·`JITSI_APP_SECRET`과 같은 값. 비밀값은 저장소에 넣지 않아요 |
| `JWT_ACCEPTED_ISSUERS`·`JWT_ACCEPTED_AUDIENCES` | 앱 ID·`jitsi` | 우리 API가 만든 입장권만 받아요 |
| `JVB_ADVERTISE_IPS` | 서버 공인 IP | 영상 중계가 바깥에서 닿을 주소예요 |
| `JICOFO_AUTH_PASSWORD`·`JVB_AUTH_PASSWORD` | 무작위 값 | 부품끼리 쓰는 비밀번호예요 |

## 녹음 (custom-config.js)

담임이 앱의 화상 화면에서 [녹음 시작]을 누르면 **담임 기기 안에서** 방 안 소리(담임 마이크+보호자 목소리)를 하나로 섞어 녹음해요. 서버는 녹음에 일을 더 하지 않아요.

- [`custom-config.js`](custom-config.js)를 `~/.jitsi-meet-cfg/web/custom-config.js`로 두고 `docker compose restart web` 해요. Jitsi 공식 배포판이 이 파일을 `config.js` 끝에 붙여요.
- [`custom-interface_config.js`](custom-interface_config.js)도 같은 폴더(`~/.jitsi-meet-cfg/web/`)에 같이 두고 `docker compose restart web` 해요. 영어로 설정된 기기에서도 방 안내가 한국어로 떠요.
- `custom-config.js`가 하는 일은 셋이에요.
  - **마이크·카메라를 켠 채 바로 들어가요.** 들어가기 전 화면(prejoin)을 서버 설정으로 꺼요. 앱 주소로 끄면 Jitsi가 마이크를 끈 채 들어가서 양쪽 첫마디가 안 들려요.
  - **안내는 한국어, 방 이름은 숨겨요.** 화면 위에 뜨던 영문·숫자 방 이름이 안 보여요.
  - **녹음기.** 앱 화면 안(iframe)에 띄웠을 때만 움직여요. 앱이 시킬 때 녹음을 시작·멈춤·끝내고, 4초마다 녹음 조각을 시킨 앱 화면에만 넘겨요. 앱은 조각을 기기에 모아 두었다가 나가면 올려요(32kbps, 30분 약 7MB).
- 이 파일이 없는 방에서는 [녹음 시작]을 눌러도 '녹음 중'이 뜨지 않고 까닭을 알려 줘요. '새 창으로 열기'로 연 창에서도 녹음되지 않아요.
- 되돌리기: 두 파일을 지우고 `docker compose restart web` 해요.

## 앞단 웹 서버·방화벽

- Caddy에 화상 방 주소 하나를 더해 `reverse_proxy localhost:18080`으로 보내요. 영상·채팅 websocket도 web 부품이 안에서 넘겨서 따로 설정할 게 없어요.
- 방화벽(AWS 보안 그룹)에 **UDP 10000**을 열어요. 두 기기가 바로 연결이 안 될 때 영상이 이 통로로 와요.

## API 쪽

API 환경 값 `VIDEO_PROVIDER=jitsi`, `JITSI_URL`(화상 방 주소), `JITSI_APP_ID`, `JITSI_APP_SECRET`을 넣으면 접속 응답(`POST /consultations/{booking_id}/join`)의 `room_url`이 `<JITSI_URL>/<방 이름>?jwt=<입장권>`이 돼요. 응답 모양은 그대로라 화면은 바뀌지 않아요. `JITSI_APP_SECRET`이 비어 있으면 입장권 없이 `JITSI_URL`(기본 공개 Jitsi) 주소만 줘요.
