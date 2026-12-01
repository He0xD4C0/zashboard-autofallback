# Zashboard · Mihomo

Zashboard manages one local Mihomo core. The browser interface, core lifecycle controls, and Mihomo API share one management address. The container keeps the core, subscriptions, routing rules, and active configuration on a persistent volume.

## Run the stack

Follow the [deployment and data-volume guide](docs/managed-panel.md) to configure the secret, seed a fresh volume, and start the Compose service. Open `http://<host>:19091` and sign in with the configured `DEV_API_SECRET`. The same address serves the Mihomo API under `/mihomo-api/`.

Use **Core management** to start, stop, or restart the container's Mihomo process. From the host, run:

```bash
docker compose -f compose.example.yaml exec panel panelctl status
docker compose -f compose.example.yaml exec panel panelctl validate
```

An installed core and its published configuration support local management offline. Fetching new binaries, subscriptions, and rules requires connectivity to their sources.

## Use the interface

- **Proxies** lists node cards. Change automatic failover and its health-check interval in the page settings.
- **Exits** shows running Mihomo proxy groups and providers.
- **Diagnostics** shows the current route, node scores, and overview. Drag the score table horizontally or use the scroll controls.
- **Core management** contains subscription and rule controls.

A desktop browser shows navigation, page content, and page settings side by side. On a narrow screen, open **Page settings** from the navigation controls.

See the [GUI function and route map](docs/gui-function-map.md) for navigation and migration of existing bookmarks.

## Browser support

Chrome 111+, Firefox 128+, and Safari 16.4+.
