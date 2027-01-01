# go2rtc-proxy

Home Assistant 自定义集成：把 go2rtc 的 WebSocket / 抓帧 / PTZ 接口挂到 HA 自己的同源路径下。

## 为什么需要

HA 页面经反向代理或远程域名访问时，前端 iframe / JS 直接连接局域网里的 go2rtc（如 `http://192.168.1.50:1984`）容易被浏览器的 **Private Network Access（PNA）** 或跨源策略拦掉。
本集成在 HA 内部做一层透传代理，浏览器只需要访问 HA 的同一个源：

| 用途 | 路径 |
|---|---|
| WebSocket 流 | `/api/go2rtc_proxy/{secret}/ws?src=<stream>` |
| 当前帧 JPEG | `/api/go2rtc_proxy/{secret}/frame.jpeg?src=<stream>` |
| PTZ 转动 | `/api/go2rtc_proxy/{secret}/ptz?src=<stream>&dir=left\|right\|up\|down` |

`<stream>` 是 go2rtc 配置里的流名称。

## 安装

### 方式 A：HACS 自定义仓库

1. HACS → 右上角菜单 → **自定义仓库 / Custom repositories**
2. 添加 `https://github.com/yqi-dev/go2rtc-proxy`，类别选 **Integration**
3. 下载 **go2rtc Proxy**，重启 Home Assistant

### 方式 B：手动

把 `custom_components/go2rtc_proxy/` 整个目录拷到 HA 的 `/config/custom_components/`，重启 Home Assistant。

## 配置

`configuration.yaml`：

```yaml
go2rtc_proxy:
  secret: "replace-with-a-long-random-string"
  upstream: "http://192.168.1.50:1984"
```

- `secret`（必填）：URL 路径里的访问口令，建议用 16 位以上随机串
- `upstream`（可选，默认 `http://127.0.0.1:1984`）：HA 能访问到的 go2rtc 地址（不要带结尾 `/`）

改完 `ha core restart`（或重启 HA）。

## 前端用法示例

```js
// WebSocket（相对路径，自动跟随当前 HA 域名 / https）
const ws = new WebSocket(
  `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}` +
  `/api/go2rtc_proxy/${secret}/ws?src=${stream}`
);

// 当前帧
const img = new Image();
img.src = `/api/go2rtc_proxy/${secret}/frame.jpeg?src=${stream}&t=${Date.now()}`;
```

> 注意：返回的是**当前帧**，不是持续 MJPEG；持续流走 WebSocket。

## 安全提示

- 这三个接口 `requires_auth = False`，**路径里的 secret 就是访问口令**（为了让 iframe / WebSocket 能直接使用）。请使用足够长的随机串，并只通过 HTTPS 暴露 HA。
- 本组件只做透传，不转码、不做鉴权升级；不要把 go2rtc 的 1984 端口直接暴露公网。
- PTZ 接口取决于 go2rtc 版本和摄像头是否支持 PTZ。

## 兼容性

- Home Assistant 2024.x+（自定义集成，`dependencies: ["http"]`）
- go2rtc 1.8+（`/api/ws`、`/api/frame.jpeg`、`/api/ptz`）

## License

MIT
