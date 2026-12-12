# Предлокальный аудит ресурсов и рисков — 2026-12-03

Статус: исторический архитектурный и кодовый review Stage 3 Phase 0 / PR #173; код теперь селективно интегрирован в cumulative PR #245, но не включён в main и не активирован. Никаких Cloud.ru ресурсов, Aiven migrations, Render services, локальных файлов или Windows Worker не создавалось/не запускалось. Документ фиксирует найденные риски и безопасный порядок дальнейшей работы.

## 1. Cloud.ru Evolution Object Storage — актуальный Free Tier

Проверено по официальным документам Cloud.ru, тарифная редакция 260918 (вступила в силу 28.09.2026).

Для STANDARD:
- 15 ГБ хранения в месяц;
- 100 000 PUT, 100 000 POST и 100 000 LIST;
- 1 000 000 GET и 1 000 000 HEAD;
- первые 10 ТБ исходящего трафика в месяц бесплатны для хранилища в целом.

Лимиты выделяются на организацию, а не на каждый bucket. Остатки операций не переносятся. Подробная документация Object Storage описывает бессрочный бесплатный объём хранения/операций для STANDARD; 10 ТБ egress распространяются на любой класс. Отдельная маркетинговая страница Cloud.ru также показывает отдельные пакеты Cold/ICE с собственными лимитами и бонусами; их условия отличаются от стандартного Free Tier и должны быть подтверждены в личном кабинете. Наш проект на эти пакеты не рассчитывает и использует STANDARD.

Официальные источники:
- https://cloud.ru/docs/s3e/ug/topics/overview__free-tier
- https://cloud.ru/docs/s3e/ug/topics/overview__limitations
- https://cloud.ru/documents/tariffs/evolution/object-storage
- https://cloud.ru/documents/contracts/terms-of-service/evolution/object-storage/description-object-storage
- https://cloud.ru/offers/free-tier

Тариф сверх бесплатного порога (цена с НДС по редакции 260918):
- Standard storage свыше 15 ГБ: 1,83915 ₽/ГБ/месяц;
- PUT/POST/LIST: 0,1098 ₽ за 1 000 операций;
- GET/HEAD: 0,03294 ₽ за 1 000 операций;
- исходящий трафик свыше 10 ТБ: 1,1712 ₽/ГБ.

### Обязательные настройки при создании

1. Создать только приватный bucket класса STANDARD в ru-central-1; не включать public ACL/policy.
2. Проверить организационные квоты: документация указывает, что стандартная квота класса хранения по умолчанию может быть 0 ГБ. Выделить нужную квоту в пределах Free Tier.
3. Вручную задать максимальный размер bucket (документация позволяет ограничить его через личный кабинет; API создания bucket не задаёт этот лимит). Рекомендуемый стартовый hard cap — 15 ГБ, с мониторингом заполнения и заранее согласованной процедурой расширения.
4. Проверить, что Object Versioning и Object Lock не включены без осознанной необходимости. При versioning повторные PUT одного ключа могут хранить дополнительные версии и увеличивать объём.
5. Не включать COLD/ICE для фотографий объявлений. Для текущего pipeline нужен STANDARD и быстрый доступ.
6. Не создавать ради этого проекта VM, публичный IP, Container Apps, DNS, Kubernetes или другие дополнительные сервисы Cloud.ru. Сам пустой bucket не является постоянно работающим compute-процессом; расходы Object Storage возникают от фактически хранимых байтов, операций и исходящего трафика. На странице Free Tier отдельно указаны лишь 25 vCPU-hours и 50 GB RAM-hours для Container Apps; сверх них сервис тарифицируется. Наш worker размещается на Render, Container Apps не нужен.
7. Учитывать, что при нулевом/отрицательном балансе Cloud.ru может блокировать API; при непогашенном долге ресурсы могут быть удалены через 30 дней. Free Tier не следует считать заменой контролю баланса и биллинга.

## 2. Сколько операций будет потреблять наш pipeline

Текущий успешный Telegram ingest на один файл:
- 1 Telegram getFile + download (это не Cloud.ru);
- 1 Cloud.ru PUT;
- 1 Cloud.ru HEAD для проверки;
- PostgreSQL enqueue/claim/complete.

Presigned URL генерируется локально boto3 и сам по себе не создаёт S3 PUT/GET. GET/egress появляются при последующем восстановлении/скачивании объекта. В текущем executor нет регулярных S3 LIST/GET polling.

Оценка при одной попытке на файл:
- 100 000 бесплатных PUT — до 100 000 файлов/месяц;
- при 10 фото на объявление — до 10 000 объявлений/месяц по лимиту PUT;
- 1 000 000 HEAD — запас примерно в 10 раз больше лимита PUT;
- 15 ГБ storage — около 15 000 файлов по 1 МБ, 7 500 по 2 МБ или 5 000 по 3 МБ. При 10 фото это примерно 1 500 / 750 / 500 объявлений соответственно.

В реальности первым ограничением, вероятнее всего, станет объём 15 ГБ, а не число операций. Это ориентиры, не прогноз фактического размера фотографий.

### Риски скрытого потребления

- Повторная попытка после успешного PUT, но до PostgreSQL READY commit, повторяет PUT того же детерминированного ключа. Объект не дублируется при выключенном versioning, но операция PUT расходуется снова.
- При включённом Object Versioning повторные PUT могут оставить дополнительные версии объекта.
- Удаление/замена черновика не удаляет Cloud-объекты: автоматического retention/cleanup пока нет. Старые версии и media orphan assets могут постепенно заполнить bucket.
- Каждая выдача восстановленного файла расходует GET и исходящий трафик.
- Multipart сейчас не используется: фотографии загружаются одним PutObject. Не вводить multipart без необходимости; для больших объектов заранее определить abort-incomplete-multipart policy.
- Ошибки credentials/bucket откладывают задания без расходования attempts; это защищает очередь от dead-letter, но при неверной конфигурации очередь может долго стоять. Нужен отдельный operational alert по возрасту самого старого pending/retry job.

## 3. Постоянные процессы и «плата за простой»

### Cloud.ru
В текущем проекте Cloud.ru используется только как планируемое Object Storage. Cloud.ru VM/Container Apps/публичный IP/DNS не создавались. Поэтому нет Cloud.ru compute, который должен был бы потреблять vCPU/RAM просто от включённого сервиса.

### Render
Будущий Render Background Worker — отдельный постоянно работающий ресурс Render, а не Cloud.ru. Он будет опрашивать PostgreSQL даже при пустой очереди и может тарифицироваться за всё время работы. Его нельзя создавать/запускать до отдельного согласования плана и стоимости. Cron вместо постоянного worker можно сравнить позже, но он увеличит задержку T2 и усложнит lease/overlap; пока не менять топологию без измерений.

### PostgreSQL polling
До этого аудита media executor опрашивал PostgreSQL каждые 2 секунды даже при пустой очереди: до 43 200 idle polls в сутки на один процесс. При выключенном DATABASE_POOL_ENABLED каждый poll создаёт/закрывает отдельное DB connection; это не расход Cloud.ru, но лишняя нагрузка на Aiven и Render.

В этом review добавлен adaptive idle backoff: базовая задержка после активности сохраняется, а пустая очередь увеличивает интервал 2 → 4 → 8 → 16 → 30 секунд; при появлении работы интервал сбрасывается. После выхода на 30 секунд steady-state — около 2 880 idle polls/сутки вместо 43 200 (примерно на 93% меньше). Reconciliation по-прежнему запускается при старте и раз в 60 секунд. Проверить CI на новом commit SHA.

## 4. Найденные проблемы и улучшения по проекту

### P0 — до первого live Cloud.ru теста

1. **Bucket guardrails:** private STANDARD, организационная Standard quota, hard cap 15 ГБ, versioning/object lock off (если нет отдельной причины), проверить usage организации до создания, чтобы чужие бакеты не съели общий Free Tier.
2. **Retention/cleanup contract:** определить, сколько хранить медиа незавершённых черновиков, когда считать asset orphan, как удалять объект и метаданные согласованно. Не удалять ничего автоматически до появления проверенного правила и тестов.
3. **Billing/usage alerts:** контроль 70/85/95% storage, PUT и GET/HEAD; алерт по Cloud.ru расходу сверх Free Tier и по возрасту очереди. Не полагаться на то, что небольшая цена означает отсутствие риска.
4. **Retry idempotency — реализовано и протестировано в PR #173:** HEAD-before-PUT выполняется только начиная со второй попытки. Если детерминированный объект уже существует и совпадают размер + SHA-256 metadata, повторный PUT пропускается; при отсутствии ключа выполняется обычный PUT + HEAD, при несовпадении объект перезаписывается и снова проверяется. Ошибки авторизации/отсутствующего bucket не маскируются как отсутствие ключа. Первая успешная попытка не получает дополнительного HEAD и не замедляется. Это сознательный баланс: на retry добавляется один HEAD, зато может быть сэкономлен повторный PUT и сетевой upload.
5. **Live compatibility:** локальные SDK/stub tests не доказывают работу Cloud.ru. Первый live test — только отдельный private non-production bucket, одна тестовая фотография, проверка PUT checksum, HEAD, private GET и удаления тестового объекта; отдельно согласовать.

### P1 — до локального Avito/Cian spool

1. **Presigned API отсутствует.** Сейчас есть storage helper для presigned PUT/GET, но нет server endpoints для авторизованной выдачи URL, регистрации upload intent, подтверждения upload и восстановления. Endpoint должен сам формировать key из server-generated asset UUID; клиент не должен передавать произвольный bucket/key. Проверять user/team ownership, MIME, declared size, SHA-256, expiry, asset/job state и staging service identity.
2. **Restore path пока Telegram-first.** Редактор и VK publish сейчас восстанавливают фотографии через Telegram file_id. Cloud copy создаётся отдельно, но fallback на Cloud.ru для восстановления в UI/VK ещё не подключён. После локального spool это станет реальным резервным каналом; добавить Cloud restore fallback и сверку порядка/числа фото.
3. **Local Worker Base64 payload не ограничен общим объёмом.** Avito/Cian кодируют до 10 фото в Base64 и передают одним JSON payload; Cian загружает response.content целиком. Base64 увеличивает payload примерно на треть, а параллельные копии байтов повышают RAM. До прямой presigned upload схемы ввести потоковое скачивание, per-photo и total-album byte caps, MIME/dimension checks и тесты HTTP body limit. Не менять лимит 10 фото и не ухудшать качество без отдельного решения.
4. **Local Worker idle polling и timeout.** При TEAM_QUEUE_MODE текущий цикл каждые 2 секунды вызывает и /catalog-vk/process-next, и /team-worker/claim: потенциально 86 400 HTTP calls/сутки при пустой очереди. При этом catalog endpoint вызывается с timeout=210 секунд перед claim parser job; если он зависнет/замедлится, обработка новых Avito/Cian ссылок может задержаться до 210 секунд. Это не Cloud.ru usage, но нагрузка на Render/Aiven и локальный канал. Отдельно ограничить частоту catalog outbox poll (например, раз в 10 секунд) и сократить его timeout до 5–10 секунд; parser queue оставить с быстрым poll. Для этой оптимизации нужны отдельные tests и проверка T1.
5. **DB pool policy.** Worker runbook сейчас оставляет DATABASE_POOL_ENABLED выключенным, а database.py при включении создаёт per-process pool min_size=1/max_size=4. Для отдельного media worker измерить соединения/checkout и задать небольшой pool (1–2), только после проверки Aiven connection limits; не включать 4 connection pool автоматически. Telegram file_id хранится в source_reference JSONB для повторного получения файла: считать его чувствительным capability-reference, ограничить доступ к таблицам и не выводить в логи/метрики/экспорт.
6. **Local durability:** atomic spool manifest, relative paths only, fsync+rename, checksum, restart recovery, disk-full handling, bounded queue, VPN-aware retries, and cleanup only after Cloud HEAD verification + PostgreSQL commit. Local server can be offline; Youla/Telegram must stay independent.
7. **VPN network test:** all Avito/Cian and Worker→Cloud.ru performance measurements on the Windows machine with VPN ON. Record DNS/TCP/TLS, throughput and p50/p95, but never persist egress IP. Verify whether S3 endpoint routes through VPN and whether split tunnel affects it.
8. **Chrome safety:** no concurrent parsers against one persistent Chrome profile; visible browser/manual challenge remains. Do not automate CAPTCHA solving.

### P2 — project hygiene / reliability

1. **Documentation drift:** ARCHITECTURE.md, AVITO_CIAN.md, LOCAL_WORKER_INTEGRATION.md and GIT_STATE.md carry older dates and partially describe legacy in-memory worker paths. Keep history, but add a single current architecture map that clearly distinguishes production, Frankfurt staging, local Worker, PostgreSQL queue, and media sync.
2. **Operational metrics:** track queue depth, oldest pending age, retries by error class, dead-letter count, bytes uploaded, PUT/HEAD/GET counts, storage usage, T1 and T2 p50/p95. Never log bot token, Telegram file_id, presigned URL, owner phone, or raw listing content.
3. **Data lifecycle:** distinguish draft media, catalog-owned media, and source-listing media. Ensure property deletion, draft deletion, source listing retention and media deletion do not create orphan metadata or remove an object still referenced by another property.
4. **Single source of truth:** PostgreSQL owns queue/asset state; object storage owns binary bytes; local spool owns durable local originals until cloud verification+DB commit. No Redis dependency for media queue.
5. **No production side effects:** no public VK posts, Telegram webhook changes, migrations, production deploys, or local Windows operations as part of this audit.

## 5. Recommended order

1. Review and merge Phase 0 only after current-head CI and user approval; migration 011 still requires separate guarded staging authorization.
2. Before bucket provisioning, verify organization usage/quota and set private STANDARD bucket + hard size cap + versioning off.
3. Add storage usage/billing/queue-age observability and HEAD-before-PUT recovery optimization.
4. Provision the private non-production bucket; perform one explicitly authorized live compatibility test.
5. Add presigned upload/complete/restore endpoints and Cloud restore fallback.
6. Implement local spool and bounded streaming upload contract; only then connect Windows Worker.
7. Run VPN-on benchmarks and controlled Avito/Cian E2E.
8. Create/deploy Frankfurt media worker only after user approval of Render plan, migration window, service ID allowlist and secrets.

## 6. Current verified boundary

- PR #173 remains Draft/open as source history; the media code is selectively integrated into PR #245, which is still Draft/open/unmerged.
- Migration 011 authored only; not applied.
- No bucket, key, Cloud.ru request, Render worker, deployment, local file access, Windows Worker, Telegram/VK write, or production operation performed.
- Frankfurt Auto Deploy remains OFF; production and Oregon staging untouched.
- The adaptive polling code change is isolated in PR #173. Code head ac03efc481db112e9dd41b245aaf2d573ff5be7f passed Python CI (663 passed, 1 skipped, 38 subtests) and UI/cache CI; the last completed PostgreSQL 16 integration remains 2 passed because no DB/migration code changed in the polling commits.
