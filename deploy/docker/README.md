# Docker release

The planned release image starts a supervised local workbench and its pinned engine components. A named volume mounted at `/var/lib/persistent-atp` holds application and engine data. A foreground client connects inside the container through `docker exec -it persistent-atp atp`.

Add the Dockerfile here once the runnable service and pinned runtime components are available. Qualify container recreation with the same volume and zero published host ports. [Launch and storage contract](../../docs/interface-spec.md#two-ways-to-run-the-same-application)
