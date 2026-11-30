# Docker reference build

From the engine checkout on this branch, build the reference image and then the terminal image. The workbench build uses the application directory as its context.

```sh
docker compose --profile reference build reference-init
docker build -f atp-workbench/deploy/docker/Dockerfile -t atp-workbench:dev atp-workbench
docker run -d --name atp-workbench --restart unless-stopped \
  --mount source=atp-workbench-data,target=/var/lib/persistent-atp atp-workbench:dev
docker exec -it atp-workbench atp
```

The entry point runs one local service. Worker and terminal communicate through the volume using SQLite and a private FIFO. Use `exit` to detach the prompt and `docker stop atp-workbench` to stop the container. Reattach after `docker start atp-workbench`. Retain the named volume when replacing a container.

This development image uses the key-free scripted receiver. A published image with the production prover and qualified natural-language intake is a later release target. [Distribution specification](../../docs/interface-spec.md#two-ways-to-run-the-same-application)
