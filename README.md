# 京东云亚瑟 AX1800 Pro（RE-SS-01）刷入 OpenWrt 完整步骤

> 实测设备：JDCloud 亚瑟 AX1800 Pro（`RE-SS-01`，IPQ6000 + 512MB RAM + 64G eMMC）
> 实测原厂版本：`4.5.1.r4533`　最终系统：`ImmortalWrt SNAPSHOT r43295-2fe3065ade`
> 全程免拆机（无需 TTL / 9008），仅需一次"断电 + 按住 reset 上电"的物理动作。

---

## 0. 准备清单

| 文件 | 来源 | 校验值 |
|---|---|---|
| `uboot-ipq60xx-jdcloud_re-ss-01-260907_172823_3e89586.bin`（640KB） | `https://godsun.pro/jdc9008/` | MD5 `8dc7c888f85c0c1f8a5abd5f037a517b` |
| 扩容 GPT（自制，见 §4） | 由原机 GPT 生成 | 主表+备份表 CRC 自校验 |
| `immortalwrt-qualcommax-ipq60xx-jdcloud_re-ss-01-squashfs-sysupgrade.bin` | `https://mirror.zju.edu.cn/immortalwrt/snapshots/targets/qualcommax/ipq60xx/` | SHA256 `9039a3d9f8988a73dc0061e8e417298e9aa56ca8df17ef266f1786131026f114` |

> ⚠️ GitHub Release 资产在国内基本不可达，固件请用 `downloads.immortalwrt.org` 或 ZJU 镜像。

**网络准备**：电脑用网线接路由器 LAN 口；路由器**暂不插 WAN**（避免原厂自动升级）。
**默认地址**：原厂后台 `http://192.168.68.1/PC/main.html`，管理密码即 WiFi 密码。

---

## 1. 开启 root（telnet）

原厂固件 `set_port_forward` 存在命令注入，可在登录后台后调用：

```powershell
# 1) 取 session
POST http://192.168.68.1/jdcapi
{"jsonrpc":"2.0","id":1,"method":"call",
 "params":["00000000000000000000000000000000","session","login",
           {"username":"root","password":"<管理密码>","timeout":0}]}
# 返回 result[1].ubus_rpc_session

# 2) 注入执行（依次执行两条命令）
POST http://192.168.68.1/jdcapi
{"jsonrpc":"2.0","id":1,"method":"call",
 "params":["<session>","jdcapi.static","set_port_forward",
           {"on-off":1,"name":"t1","proto":"TCP",
            "src-dport":"1234;`factory_hm info telnet 1`",
            "ipaddr":"192.168.1.100","dest-port":"80","edit":1}]}
# 再把 src-dport 换成  "1234;`telnetd`"
```

成功后：`telnet 192.168.68.1` → 用户 `root`，密码 = 后台管理密码。

> 也可在 Chrome 后台按 F12 用 `gwrt.uk` 的 telnet.mini.js 书签脚本完成同样操作。

---

## 2. 全量备份（必须做）

```sh
D=/mnt/mmcblk0p27/emmc_backup          # 64G 大分区，先确认 df -h 里可用
mkdir -p $D && cd $D
for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26; do
  dd if=/dev/mmcblk0p$i of=p$i.bin bs=1M 2>/dev/null
done
dd if=/dev/mmcblk0 of=gpt_primary.bin bs=512 count=34
SEC=$(blockdev --getsz /dev/mmcblk0)
dd if=/dev/mmcblk0 of=gpt_backup.bin bs=512 skip=$((SEC-33)) count=33
md5sum p*.bin gpt_primary.bin gpt_backup.bin > md5sums.txt
sync
```

**把文件取回电脑**（原厂 web 无 httpd、无 scp，用 bind mount 复用 80 端口的 web 服务）：

```sh
mount --bind /mnt/mmcblk0p27/emmc_backup /www/webdav
```

然后在电脑上 `http://192.168.68.1/webdav/p15.bin` 逐个下载，本地 `Get-FileHash -Algorithm MD5` 与 `md5sums.txt` 全量比对（本机 28 个文件全部一致）。
`p15`（ART/MAC/校准）是救砖关键，务必单独保存。

---

## 3. 刷入 U-Boot（不可逆，先回读校验）

```sh
cd /tmp
# 让路由器自己从网上取（WAN 通则可用），或 nc 从电脑推
curl -k -L -o uboot.bin https://godsun.pro/jdc9008/uboot-ipq60xx-jdcloud_re-ss-01-260907_172823_3e89586.bin
md5sum uboot.bin     # 必须 = 8dc7c888f85c0c1f8a5abd5f037a517b

dd if=uboot.bin of=/dev/mmcblk0p13
sync
dd if=uboot.bin of=/dev/mmcblk0p14        # A/B 双槽
sync
dd if=/dev/zero of=/dev/mmcblk0p2 bs=256K count=1   # 清 A 启动配置
dd if=/dev/zero of=/dev/mmcblk0p3 bs=256K count=1   # 清 B 启动配置
sync
```

回读校验（必须都等于源文件 MD5）：

```sh
dd if=/dev/mmcblk0p13 bs=128K count=5 2>/dev/null | md5sum
dd if=/dev/mmcblk0p14 bs=128K count=5 2>/dev/null | md5sum
```

进 U-Boot：**拔电 → 按住 reset 不放 → 插电 → 灯闪 3 次后常亮 → 松开 reset**。
电脑会自动从 U-Boot 拿到 `192.168.3.x`，浏览器打开 **http://192.168.3.3**。

---

## 4. 扩容 GPT（2G rootfs + 12M 双 HLOS + 55G 存储）

原厂 GPT 只有 60M rootfs、6M HLOS，且插件/log/swap 分区对 OpenWrt 无用。本机实测可用布局：

| 分区 | 名称 | 大小 | 说明 |
|---|---|---|---|
| p1–p15 | 保持原样 | — | SBL1/CDT/APPSBL/ART 一律不动 |
| p16 / p17 | `0:HLOS` / `0:HLOS_1` | 12M / 12M | 双槽对称，避免 B 槽溢出 |
| p18 / p20 | `rootfs` / `rootfs_1` | 2048M / 60M | 主 rootfs 2G |
| p19 / p21 | `0:WIFIFW` | 4M | 不动 |
| p22 | `legacy_data` | 20M | 原 rootfs_data 改名，避免重名 |
| p23 | `0:ETHPHYFW` | 512K | **位置不可移动**（网口固件） |
| p24 | `rootfs_data` | 4096M | 数据分区 |
| p25 | `storage` | 剩余 ≈49.9G | 用户存储 |

生成方法（基于原机 `gpt_primary.bin`）：解析 GPT 头（`EFI PART`，entry array 在 LBA2），重写 p16–p27 的 `first/last LBA` 与名称，`zlib.crc32` 重算分区表 CRC 与头部 CRC，并同步生成尾部备份表（33 扇区，位于 `(扇区数-33)*512`）。
关键约束：`LastUsable = 总扇区数-34`、`AltLBA = 总扇区数-1`、各分区首尾必须严格连续。

### 通过 U-Boot Web 写 GPT + 固件（脚本化）

```powershell
# 1) 上传 GPT（字段名 ptable）
curl.exe -s -F "ptable=@gpt-final-primary.bin" http://192.168.3.3/upload
#   → {"status":"success","info":{"upload_id":"67634689","md5":"...","size":"17408","type":"GPT (Single Image for eMMC device)"}}
# 2) 真正写盘
curl.exe -s -F "auto_reboot=false" -F "upload_id=67634689" http://192.168.3.3/result

# 3) 上传固件（字段名 firmware），并自动重启
curl.exe -s -F "firmware=@immortalwrt-ss-01-sysupgrade.bin" http://192.168.3.3/upload
curl.exe -s -F "auto_reboot=true" -F "upload_id=<新id>" http://192.168.3.3/result
```

校验：`GET /sysinfo` 查看分区表（应见 `HLOS 12M / rootfs 2048M / storage 55420M`）；上传与写盘返回的 `md5` 必须与本地一致。

> 写入 GPT 后**不要**直接重启原厂系统，紧接着刷固件即可。

---

## 5. 首次启动与 overlay 关键修复

U-Boot 刷完自动重启，系统默认 LAN `192.168.1.1`，SSH `root`（无密码）。

```sh
/etc/openwrt_release        # ImmortalWrt SNAPSHOT r43295 / qualcommax-ipq60xx
df -h                       # 若 /overlay 显示 tmpfs → 说明 overlay 没建起来
```

**坑**：该 snapshot 内核只有 `squashfs/ext4`，**没有 f2fs**；而 fstools 只会执行 `mkfs.f2fs -l rootfs_data`，失败后回落内存 overlay（重启即丢配置）。

正确解法：在 rootfs 分区尾部按 fstools 的偏移建 **ext4**（fstools 按魔数识别）：

```sh
# 从 dmesg 看 fstools 实际使用的 loop 大小反推偏移：
#   loop0: capacity 4194304 → 4175232  (差 19072 扇区 = 9764864 字节 = 64K 对齐)
# 即 offset = round_up(squashfs bytes_used(9748100), 65536) = 9764864
losetup -o 9764864 -f /dev/mmcblk0p18       # 该 loop 的容量必须是 4175232 扇区
mkfs.ext4 -q -F -L rootfs_data /dev/loop0   # 1.9G
losetup -d /dev/loop0
reboot
```

重启后应见：

```
/dev/loop0     1.9G  ...  /overlay
overlayfs:/overlay 1.9G ... /
logread 里有: "mount_root: switching to ext4 overlay"
```

> ❌ 千万不要用 256K 对齐（9961472）去算——写到 offset 0 会覆盖 squashfs。
> 万一覆盖：从 `sysupgrade.bin`（tar）里提取成员 `root`（squashfs，9750528 字节）后 `dd` 回 `/dev/mmcblk0p18` 即可无损恢复，无需重刷。

---

## 6. 系统配置

```sh
# 6.1 网页后台（snapshot 默认不含 LuCI，需联网安装）
apk update
apk add luci luci-i18n-base-zh-cn
/etc/init.d/uhttpd enable && /etc/init.d/uhttpd restart

# 6.2 挂载大分区
mkfs.ext4 -q -F -L rootfs_data /dev/mmcblk0p24
mkfs.ext4 -q -F -L storage     /dev/mmcblk0p25
uci add fstab mount; uci set fstab.@mount[-1].target='/mnt/data'
uci set fstab.@mount[-1].device='/dev/mmcblk0p24'; uci set fstab.@mount[-1].fstype='ext4'
uci set fstab.@mount[-1].options='rw,noatime'; uci set fstab.@mount[-1].enabled='1'
uci add fstab mount; uci set fstab.@mount[-1].target='/mnt/storage'
uci set fstab.@mount[-1].device='/dev/mmcblk0p25'; uci set fstab.@mount[-1].fstype='ext4'
uci set fstab.@mount[-1].options='rw,noatime'; uci set fstab.@mount[-1].enabled='1'
uci commit fstab; mkdir -p /mnt/data /mnt/storage

# 6.3 无线（WPA2）
uci set wireless.default_radio0.ssid='AX1800Pro-5G'
uci set wireless.default_radio0.encryption='psk2+ccmp'
uci set wireless.default_radio0.key='<WiFi密码>'
uci set wireless.default_radio1.ssid='AX1800Pro'
uci set wireless.default_radio1.encryption='psk2+ccmp'
uci set wireless.default_radio1.key='<WiFi密码>'
uci commit wireless && wifi reload

# 6.4 主机名/时区/密码
uci set system.@system[0].hostname='AX1800Pro'
uci set system.@system[0].timezone='CST-8'
uci set system.@system[0].zonename='Asia/Shanghai'
uci commit system
passwd root

# 6.5 改 LAN 网段（可选）
uci set network.lan.ipaddr='192.168.100.1'; uci commit network
/etc/init.d/network restart   # SSH 会断开，电脑需重新 DHCP
```

改完 LAN 网段后：电脑要重新拿地址（拔插网线 / 重连 WiFi），再用新地址访问；记住旧书签会失效。

---

## 7. WAN 与上游

默认 `wan` = DHCP client。若上游是主路由，**必须插上游的 LAN 口**（插上游 WAN 口不会发 DHCP，本次就踩到：能 ARP 到上游机身 MAC 但拿不到地址、网关 ARP 全无响应）。
其他情况：

```sh
# PPPoE
uci set network.wan.proto='pppoe'
uci set network.wan.username='<宽带账号>'
uci set network.wan.password='<宽带密码>'
uci commit network && ifup wan
```

---

## 8. 验收清单

```sh
ip -4 addr show br-lan            # LAN 地址
ip -4 addr show wan; ip route     # WAN 地址 + default route
df -h                             # /overlay 为块设备；/mnt/storage 可用
iwinfo | grep -E 'ESSID|Encryption'
logread | grep -iE 'overlay|rootfs'   # switching to ext4 overlay
/etc/init.d/uhttpd status         # running
```

重启一次后复查以上各项，确认全部持久化。

---

## 9. 回退 / 救砖

| 场景 | 做法 |
|---|---|
| 只想换固件 | 进 U-Boot Web（拔电+按 reset 上电 → `192.168.3.3`）重刷 `firmware` |
| 分区表损坏 | U-Boot Web 上传 `gpt-final-primary.bin`（`ptable` 字段）重写 |
| 想回原厂 | 用备份的 `p1~p26` 按原偏移写回，或 9008 模式灌入备份 |
| 连 U-Boot 都进不去 | 9008 EDL（拆机短接 + `JDC-9008 多机型工具`），写入 U-Boot 后再刷 |

备份文件：`backup/p1.bin … p26.bin`、`gpt_primary.bin`、`gpt_backup.bin`、`md5sums.txt`
刷机文件：`fw/uboot-ipq60xx-jdcloud_re-ss-01.bin`、`gpt-final-primary.bin`、`gpt-final-backup.bin`、`immortalwrt-ss-01-sysupgrade.bin`、`root.squashfs`

---

## 10. 状态指示灯（三色灯语义）

本机硬件是 3 颗**独立** GPIO 灯：`/sys/class/leds/{red,green,blue}:status`，`max_brightness=1`（只能亮/灭，不能 RGB 混色），闪烁靠 `timer` trigger 的 `delay_on/delay_off`。`mmc0::` 是 eMMC 活动灯，不要占用。

| 状态 | 表现 | 判定条件 |
|---|---|---|
| 外网通 | 绿常亮 | `curl -m5 -w '%{http_code}' https://www.gstatic.com/generate_204` 等于 `204` |
| 仅国内通 | 蓝常亮 | 上述失败，但 `curl -m4 http://connect.rom.miui.com/generate_204` 成功 |
| 完全不通 | 红常亮 | 两个探测都失败 |
| 重连中 | 红慢闪（900ms/900ms） | **没有任何默认路由**（`ip route | grep '^default'` 为空） |

### 10.1 守护脚本 `/usr/bin/wanled`

```sh
#!/bin/sh
R=/sys/class/leds/red:status
G=/sys/class/leds/green:status
B=/sys/class/leds/blue:status
DOM_URL="http://connect.rom.miui.com/generate_204"
FOR_URL="https://www.gstatic.com/generate_204"
STATE_FILE=/tmp/wanled.state

led_off()   { echo none  > "$1/trigger" 2>/dev/null; echo 0 > "$1/brightness"; }
led_on()    { echo none  > "$1/trigger" 2>/dev/null; echo 1 > "$1/brightness"; }
led_blink() { echo timer > "$1/trigger" 2>/dev/null; echo 900 > "$1/delay_on"; echo 900 > "$1/delay_off"; }

apply() {
    led_off "$R"; led_off "$G"; led_off "$B"
    case "$1" in
        green) led_on "$G" ;;
        blue)  led_on "$B" ;;
        red)   led_on "$R" ;;
        blink) led_blink "$R" ;;
    esac
    echo "$1" > "$STATE_FILE"
}

wan_has_ip() { ip route 2>/dev/null | grep -q '^default'; }
dom_ok() { curl -s -m 4 -o /dev/null "$DOM_URL" >/dev/null 2>&1; }
for_ok() { [ "$(curl -s -m 5 -o /dev/null -w '%{http_code}' "$FOR_URL" 2>/dev/null)" = "204" ]; }

while :; do
    if ! wan_has_ip; then
        apply blink; sleep 5; continue
    fi
    if for_ok; then
        apply green; sleep 10
    elif dom_ok; then
        apply blue; sleep 10
    else
        apply red; sleep 6
    fi
done
```

### 10.2 服务 `/etc/init.d/wanled`

```sh
#!/bin/sh /etc/rc.common
START=95
USE_PROCD=1

start_service() {
    procd_open_instance wanled
    procd_set_param command /usr/bin/wanled
    procd_set_param respawn 3600 5 5
    procd_set_param stdin "/dev/null"
    procd_close_instance
}
```

```sh
chmod +x /usr/bin/wanled /etc/init.d/wanled
/etc/init.d/wanled enable && /etc/init.d/wanled start
cat /tmp/wanled.state      # green / blue / red / blink
```

### 10.3 切换网络后立即刷新灯色

守护脚本统一 5s 轮询，另外用 hotplug 在**接口 up/down 的瞬间**强制重判，避免"切换了但灯还是旧颜色"：

```sh
cat > /etc/hotplug.d/iface/90-wanled <<'EOF'
#!/bin/sh
[ "$ACTION" = "ifup" ] || [ "$ACTION" = "ifdown" ] || exit 0
case "$INTERFACE" in
	wan|wan6|modem|anyconnect) /etc/init.d/wanled restart >/dev/null 2>&1 ;;
esac
exit 0
EOF
chmod +x /etc/hotplug.d/iface/90-wanled
```

四态实测（用不可达探针模拟）：

| 场景 | `state` | 灯 |
|---|---|---|
| 外网通 | `green` | 绿亮，红/蓝灭 |
| 仅国内通 | `blue` | 蓝亮 |
| 完全不通 | `red` | 红亮 |
| 无默认路由 | `blink` | 红 `trigger=timer` 慢闪 |

> 若要做分流（OpenClash 等），把 `FOR_URL` 换成 `https://www.google.com/generate_204` 更能反映"代理是否真正生效"。

## 11. USB 4G 随身 WiFi 做上行

USB 口插 4G 随身 WiFi（ZTE CDC Ethernet 类），内核自带 `cdc_ether` 驱动，免配置即可用：

```sh
dmesg | grep -i cdc_ether      # cdc_ether 1-1:1.0 eth1: register 'cdc_ether' ... ZTE CDC Ethernet Device
ls /sys/class/net              # 多出 eth1
ip -4 addr show eth1           # 例：192.168.0.170/24
ip route | grep default        # default via 192.168.0.1 dev eth1 metric 10
```

- 该网卡由 netifd 自动做 DHCP 客户端并生成默认路由
- ⚠️ 状态灯按"**默认路由是否存在**"判断通断，换成 4G 上行后依然正确；不要用 `wan` 接口名判断

### 11.1 上行优先级：有线优先、4G 兜底

目标行为：**插网线就走有线 WAN；只有 4G 时走 4G；两者都在时也有线优先。**

实现方式就是给两个上行接口配不同的 `metric`（数值小者优先），两个接口都放在 wan 防火墙区域：

```sh
uci set network.wan.metric='10'      # 有线 WAN，优先
uci set network.modem.metric='20'    # USB 4G（device eth1），兜底
uci commit network
ifdown modem; ifup modem; ifup wan
```

```sh
ip route | grep default
# default via 192.168.10.1 dev wan  src 192.168.10.154 metric 10   <- 有线（主）
# default via 192.168.0.1  dev eth1 src 192.168.0.170  metric 20   <- 4G（备）
```

实测切换（`ifdown wan` 模拟拔网线）：

| 场景 | 结果 |
|---|---|
| 有线 + 4G | 默认路由走 `wan` metric 10，`eth1` metric 20 常驻待命 |
| 拔掉有线 | 默认路由自动切到 `eth1` metric 20，**业务不中断**，灯保持绿 |
| 插回有线 | 默认路由回到 `wan` metric 10 |

## 12. 已装软件包升级（不动内核）

系统升级与软件包升级是两件事：`sysupgrade` 换内核+rootfs（风险高）；日常只需升级软件包。

```sh
sysupgrade -b /root/bak/cfg-before-upgrade.tar.gz   # 先备份配置（本次约 27MB）
apk update
apk upgrade --available                            # 实测升级 72 个包，RC=0
apk list --installed | wc -l                       # 274 -> 277
```

- `kmod-*` 与内核强绑定，snapshot 源里较新的 kmod 会因内核版本不匹配被跳过，属正常
- 升级会重启 `wpad`(hostapd)，WiFi 短暂中断；`samba4`/`uhttpd` 也会按需重启
- 升级前建议备份 `/usr/bin/wanled`、`/etc/init.d/wanled`、`/etc/samba/smb.conf.template` 与 apk 仓库列表

## 13. VPN（openconnect/anyconnect）路由收窄

**现象**：服务端会推送一批超宽网段（`8.0.0.0/8`、`20.0.0.0/11`、`20.192.0.0/10`、`162.0.0.0/8` 等），把 `github.com`(`20.247.x`)、大量 Azure/AWS 地址整段吞进 VPN，而该 VPN 到不了这些目标。

典型症状：

```sh
curl -s -m 10 -o /dev/null -w '%{http_code}\n' https://github.com     # 000（走 VPN，失败）
curl -s -m 10 --interface wan -o /dev/null -w '%{http_code}\n' https://github.com   # 200（走直连，正常）
ip route get 20.247.166.64    # 20.247.166.64 dev vpn-anyconnect    <- 被劫持
```

**解法**：VPN up 后自动剪掉超宽前缀，只保留需要的网段。编辑 `/etc/hotplug.d/iface/99-anyconnect-extra`：

```sh
#!/bin/sh
[ "$ACTION" = "ifup" ] && [ "$INTERFACE" = "anyconnect" ] || exit 0

ip link set vpn-anyconnect mtu 1300

# 需要保留（真正走代理的网段）
KEEP="142.250.0.0/15 74.125.0.0/16 172.217.0.0/16 142.251.0.0/16 216.239.32.0/19 216.58.192.0/19"

sleep 2
for r in $(ip route | awk '/dev vpn-anyconnect/ {print $1}'); do
	p=${r#*/}
	case " $KEEP " in *" $r "*) continue ;; esac
	[ "$p" -lt 16 ] && ip route del "$r" dev vpn-anyconnect 2>/dev/null
done

for r in $KEEP; do ip route add $r dev vpn-anyconnect 2>/dev/null; done
```

**实测效果**（VPN 重连后自动生效）：

| 项 | 收窄前 | 收窄后 |
|---|---|---|
| VPN 路由条数 | 35 | **21** |
| 最宽前缀 | `/8` | `/15`（UCI 明确指定） |
| `github.com` | `000` | **`200`** |
| `142.250.4.139`（Google） | 走 VPN | 仍走 VPN |

> 剪枝阈值用「前缀 < `/16`」，比它更精确的路由（Telegram `149.154.160.0/20`、Facebook `157.240.0.0/17` 等）全部保留，代理覆盖面基本不变。

## 14. 同款第二台（128G 版）新机安装清单

`AX1800 Pro` 有 64G / 128G 两种 eMMC 容量，**同主板同 U-Boot**（`ipq60xx` / `jdcloud_re-ss-01`），因此：

| 文件 | 能否跨容量复用 | 说明 |
|---|---|---|
| U-Boot（`uboot-ipq60xx-jdcloud_re-ss-01.bin`） | ✅ 可以 | 与容量无关 |
| 系统镜像（`immortalwrt-ss-01-sysupgrade.bin`） | ✅ 可以 | 镜像大小远小于 rootfs 分区 |
| **GPT 分区表** | ❌ **必须重新生成** | 备份 GPT 头位置 = `总扇区数-1`，容量不同会不一致 |
| 分区备份 / ART | ❌ **绝对不可复用** | 每台机的 ART 含独立 MAC 与射频校准 |

### 14.1 分阶段步骤

**阶段 0 · 确认机型**

```sh
cat /proc/device-tree/model          # 期望 ipq6018-jdcloud_re-ss-01
cat /sys/block/mmcblk0/size          # 关键：记录总扇区数（64G 版为 119783424）
```

**阶段 1 · 开 telnet**：与第 1 章完全一致（走 `set_port_forward` 注入）。

**阶段 2 · 全盘备份（本机自己的，不复用旧机）**

```sh
mkdir -p /tmp/bak && cd /tmp/bak
for i in $(seq 1 27); do dd if=/dev/mmcblk0p$i of=p$i.bin bs=1M 2>/dev/null; done
dd if=/dev/mmcblk0 of=gpt_primary.bin bs=512 count=34
dd if=/dev/mmcblk0 of=gpt_backup.bin bs=512 skip=$(( $(cat /sys/block/mmcblk0/size) - 33 ))
md5sum *.bin > md5sums.txt
```

**阶段 3 · 按本机扇区数生成 GPT（在电脑上）**

```powershell
python tools\mk_gpt.py --disk <阶段0读到的扇区数> `
  --src fw\gpt-ss-01-rootfs2048M-hlos12M.bin --out-dir fw
# 产出 gpt-<disk>-primary.bin（17408B）与 gpt-<disk>-backup.bin（16896B）
```

> 校验方法：用 `--disk 119783424` 跑一遍，产物应与现成 `gpt-final-primary.bin` / `gpt-final-backup.bin` **SHA256 完全相同**（已实测一致）。

**阶段 4 · 刷 U-Boot**：与第 3 章一致，写 `p13`/`p14` 各 640KB，并把 `p2`/`p3`（BOOTCONFIG）清零。

**阶段 5 · U-Boot Web 刷分区表与固件**：`192.168.3.3` → `/upload` 传 GPT（字段 `ptable`）→ `/result`；再传 sysupgrade 镜像（字段 `firmware`）。两段式 API 见第 4 章。

**阶段 6 · 进系统后的收尾**（按第 5~13 章顺序）

1. 建 rootfs 尾部 ext4 overlay（偏移必须按 64K 对齐算，见第 5 章）
2. `apk update && apk add luci luci-i18n-base-zh-cn`
3. 挂载 `rootfs_data` / `storage`（新机 storage 容量约为 64G 版的两倍）
4. 配 WiFi、改 root 密码、改 LAN 网段
5. 部署 `/usr/bin/wanled` + `/etc/init.d/wanled` + `90-wanled` 钩子（第 10 章）
6. 上行优先级 metric（第 11.1 章）
7. Samba4 共享 + 注释 `invalid users = root`（第 8 章）
8. VPN 路由剪枝钩子（第 13 章）

### 14.2 新机绝对不要做的事

- ❌ 不要刷旧机的 `p15`(ART)、`p23`(ETHPHYFW)、`p6/p7`(DEVCFG)、`p2/p3`(BOOTCONFIG)
- ❌ 不要用 64G 的 GPT（备份头会落在错误扇区，可能提示 GPT 损坏）
- ❌ 不要在未备份 ART 的情况下先刷 U-Boot

## 15. 128G（re-cs-02）机型实测：分区差异、extroot 扩容与 TTL 排障

### 15.1 re-ss-01 与 re-cs-02 的差异（同容量也要看）

两台 128G 机器（均为 `jdcloud,re-cs-02`，eMMC `SLD128 115GiB`）实测差异如下，说明**同型号不同批次也可能不一样，配置前必须现场确认**：

| 项 | 第二台 | 第三台 |
|---|---|---|
| 射频数量 | 3 个（radio0/1 + PCIe radio2） | **2 个**（radio0=5G、radio1=2.4G） |
| 5G 可用信道 | 仅 149–165（36–64 全禁） | **36–64 可用**（ch36/ch40 HE80 实测正常） |
| LAN 口 | `lan1 lan2 lan3 lan4` | **`lan1 lan2 lan3`**（三口） |
| p27 大小 | 119,214,046 K | 119,214,046 K（≈113.7G） |
| 出厂 MAC | `dc:d8:7c:57:3c:7d` | **完全相同**（出厂重号，SSID 都是 `JDCwifi_3C7D`） |

> MAC 重号意味着两台不能靠 MAC 区分；若都设成 `192.168.100.1` 并接入同一交换机，会地址冲突。区分只能靠物理位置或改其中一台网段。

默认系统信息：

```sh
cat /etc/openwrt_release     # OpenWrt SNAPSHOT r39992-7ecfc32fa1
uname -r                     # 6.18.71
# 初始 root 无密码，dropbear 用 auth_none 才能登，password="" 会被拒
```

官方固件（re-cs-02 专用，与 ss-01 不可混用）：

```
openwrt-qualcommax-ipq60xx-jdcloud_re-cs-02-squashfs-sysupgrade.bin   (14,550.3 KB)
SHA256 a1d670a03ad8842c4a5aa968481c71d7699bf5e9d2fefbb91c03d4d6112562de
```

### 15.2 extroot 扩容（推荐做法，一次成功）

默认 overlay 只有 44.9M（loop 后备），装 `samba4-libs` 就会 `No space left on device`。把 p27 做成 extroot：

```sh
mkfs.ext4 -F -m 0 -L storage /dev/mmcblk0p27
mkdir -p /mnt/tmp27
mount /dev/mmcblk0p27 /mnt/tmp27
mkdir -p /mnt/tmp27/upper /mnt/tmp27/work

# 关键：内容必须落到 upper/ 子目录，不能放分区根
printf './tmp\n./proc\n./sys\n./dev\n./mnt\n./overlay\n./rom\n./var/run\n./var/lock\n' > /tmp/ex.txt
mkdir -p /tmp/cproot
mount --bind / /tmp/cproot
tar -C /tmp/cproot -cf - -X /tmp/ex.txt . | tar -C /mnt/tmp27/upper -xf -
umount /tmp/cproot; rmdir /tmp/cproot
mkdir -p /mnt/tmp27/upper/mnt/storage
sync; umount /mnt/tmp27

uci set fstab.storage='mount'
uci set fstab.storage.device='/dev/mmcblk0p27'
uci set fstab.storage.target='/overlay'
uci set fstab.storage.fstype='ext4'
uci set fstab.storage.options='rw,noatime'
uci set fstab.storage.enabled='1'
uci commit fstab
reboot
```

重启后 `df -h /overlay` 应显示 ≈111.3G。

**两个坑**：

1. 这版 fstools 用 `upperdir=/overlay/upper` 模式，**内容放在 `/overlay` 根目录会被忽略**，重启后回落到 tmpfs，表现为 LAN 变回 `192.168.1.1`、密码丢失。发现这种情况把内容 `cp -a` 到 `upper/` 即可救回。
2. block-mount 会自动生成一堆 `target=/mnt/mmcblk0pN`（`enabled=0`）条目，其中**还有一条 `target=/overlay`**，与自建项冲突，需先删掉：

```sh
uci show fstab | grep '@mount'        # 找出指向 /overlay 的索引
uci delete fstab.@mount[9]
uci delete fstab.@mount[0]
uci commit fstab
```

顺序要**先删大索引再删小索引**，否则索引前移会删错。

### 15.3 `apk add samba4-libs` 反复报 I/O error

现象：

```
ERROR: samba4-libs-...: failed to extract ... : I/O error
```

不是空间不足（overlay 还有 111G），是**下载的包损坏**。清缓存重装即可：

```sh
rm -rf /var/cache/apk/samba4-libs*
apk add samba4-libs
```

### 15.4 TTL 串口排障（本次实测，含判定方法）

接线：`USB-SERIAL CH340` → `COM23`，115200 8N1，该机 UART 为 **1.8V 电平**。

现象：**接收正常，发送完全无效**。接收方向能抓到 65,117 字节完整启动日志（PBL/SBL/U-Boot/内核/JDCOS 起 WiFi），但设备对任何输入零响应。

排查顺序（可直接复用）：

1. **确认接收**：断电重启，抓 U-Boot 阶段输出。有输出说明 RX 线与 GND 正确。
2. **打断自动启动**：U-Boot 打印 `Hit any key to stop autoboot` 时持续回车。打不断说明发送不通。
3. **确认设备真的重启了**：如果整个窗口一条日志都没有，是没断电，不是串口问题。
4. **回环测试**（决定性）：拔掉接路由器的三根线，只在模块上把 `TX` 与 `RX` 短接，然后写入一串字符看能否自收：

```powershell
# .NET 版；Python 版用 pyserial 同理
$sp = New-Object System.IO.Ports.SerialPort "COM23",115200,'None',8,'One'
$sp.Open(); $sp.Write("HELLO-TEST`r`n")
Start-Sleep -Seconds 1; $sp.ReadExisting(); $sp.Close()
```

```python
import serial, time
s = serial.Serial("COM23", 115200, timeout=0.1)
s.write(b"HELLO-TEST\r\n"); s.flush(); time.sleep(1.2)
print(s.read(4096)); s.close()
```

判定：

| 回环结果 | 结论 |
|---|---|
| 能收到自己发的字符 | 模块正常，问题在「模块 TX → 设备 RX」这根线或焊点 |
| 收不到（两种驱动都试过） | **模块 TX 通道损坏，换模块** |

本次结论：`.NET SerialPort` 与 `pyserial` 各写入 21 字节均零回显，DTR/RTS 四种组合全试过，拔线后串口安静（`rx=0`，证明隔离正确）→ 判定 **CH340 模块 TX 通道损坏**，与接线和驱动无关。

该机启动日志里的关键事实（用于判断能否刷）：

```
Secure Boot: Off          <- 无需签名固件
Boot Interface: eMMC
console=ttyMSM0,115200n8
Description: JDBoxes jdc-ss01 4.5.3.r4546
Copy ART caldata from /dev/mmcblk0p15
Please press Enter to activate this console   <- 发送一通就能直接拿到 root shell
```

### 15.5 路由策略对齐（新机复刻用）

```sh
# 上行优先级：有线优先、4G 兜底
uci set network.wan.metric='10'
uci set network.modem='interface'
uci set network.modem.device='eth1'
uci set network.modem.proto='dhcp'
uci set network.modem.metric='20'
uci commit network

# 防火墙 wan 区要同时容纳两种上行（有 VPN 再加 anyconnect）
uci add_list firewall.@zone[1].network='modem'
uci -q add_list firewall.@zone[1].network='anyconnect'
uci commit firewall
/etc/init.d/firewall reload
```

验证：

```sh
ip route | grep '^default'    # via 192.168.10.1 dev wan ... metric 10
uci get firewall.@zone[1].network   # wan wan6 modem anyconnect
```

VPN 剪枝钩子内容见第 13 章，放在 `/etc/hotplug.d/iface/99-anyconnect-extra` 即可；没有 `anyconnect` 接口时脚本不动作，提前部署无副作用。

## 附：本次实测难点索引

1. U-Boot Web 是两段式：`/upload`（暂存）→ `/result`（写盘），只上传不会生效。
2. `dd` 清 `p2/p3` 必须在 U-Boot 已写入 p13/p14 之后做。
3. fstools 尾部 overlay 偏移 = `round_up(bytes_used, 65536)`，不是 256K。
4. snapshot 无 f2fs → overlay 必须 ext4。
5. snapshot 无 LuCI → `apk add luci`。
6. 改 LAN 网段后电脑必须重新 DHCP，否则表现为"后台打不开"。
7. WAN 插上游 WAN 口 → 永远拿不到 DHCP（表现为 carrier up、无 offer、网关 ARP 无响应）。
8. 状态灯不能用 `wan` 接口名判断通断——换 4G（`eth1`）或其他上行后会误报"重连中"，应判断默认路由。
9. 官方 apk 源 `downloads.immortalwrt.org` 传大包会僵死（`samba4-libs` 8.5MB 反复卡住），换 ZJU 镜像后正常。
10. Samba4 模板默认 `invalid users = root`，会让唯一的 root 账号被拒绝，需注释掉。
11. VPN 服务端推送的超宽路由（`/8`~`/14`）会劫持 GitHub/Azure 等无关流量，需在 hotplug 里按前缀长度剪枝。
12. extroot 的内容必须复制到 `/overlay/upper`（fstools 用 upperdir 模式），放分区根目录等于没做，重启即回落到 tmpfs。
13. `apk add samba4-libs` 报 `I/O error` 是下载包损坏，`rm -rf /var/cache/apk/samba4-libs*` 后重装即可，与磁盘空间无关。
14. 串口"能收不能发"不要急着换线：先做模块 TX↔RX 回环（拔掉设备侧三线），两套驱动都收不到即模块 TX 损坏。
15. 同型号机器（`re-cs-02`）不同批次的射频数量、可用信道、LAN 口数都可能不同，甚至出厂 MAC 重号，配置前必须现场确认。
