# F1 0.2.3 — مقارنة تكاليف التشغيل الدائم / Always-on hosting costs

**تاريخ المراجعة: 7 ديسمبر 2026، بتوقيت الرياض.** أسعار قوائم عامة من مصادر المزودين؛ لم تُشترَ موارد ولم تُختبر أهلية الحساب أو سعة الحجز. لا تشمل المقارنة رصيد النماذج أو API أو الضرائب أو فروق الصرف.

## النطاق والقرار

نموذج الحساب هو **آلة Linux افتراضية واحدة** تشغّل خدمة F1 الأصلية عبر systemd، بعاملَي Python محليين دون اتصال خارجي، مع قرص دائم. إعداد الخدمة هو `PrivateNetwork=true` و`RestrictAddressFamilies=AF_UNIX`. العاملان عمليتان داخل المضيف، وليسَا اشتراكين منفصلين. وجود عاملين على آلة واحدة لا يحمي من تعطل الآلة نفسها. إدراج IPv4 في مقارنة السعر يخص خيار إدارة المضيف، ولا يعني أن خدمة F1 تستطيع الاتصال بالإنترنت.

**ترجيح هندسي مبدئي، وليس قياس أداء:** ابدأ بمقارنة 2 vCPU و4 GB RAM لتوفير هامش للتحديثات والنسخ الاحتياطي. خيار 2 GB يصلح لمرحلة القبول الصغيرة إذا أثبتت القياسات كفايته. لا تشمل هذه التوصية تشغيل نماذج محلية أو متصفحات ثقيلة أو أعمال CPU مستمرة؛ نتيجة اختبار 48 ساعة هي التي تحسم الحجم.

## الأسعار الشهرية

| الخيار | الموارد المعلنة | الخادم | IPv4 | النسخ الاحتياطي | مجموع شهري محسوب قبل الضرائب | النقل المشمول |
|---|---|---:|---:|---|---:|---|
| Hetzner CX23، ألمانيا/فنلندا | 2 vCPU، 4 GB، 40 GB NVMe | €5.49 | €0.50 | يومي، 7 خانات؛ +20% من الخادم ≈ €1.10 | **€7.09** | 20 TB في الاتحاد الأوروبي |
| AWS Lightsail Linux، فئة 2 GB، مع IPv4 | 2 vCPU، 2 GB، 60 GB SSD | $12.00 | ضمن الحزمة | لقطات يومية؛ $0.05 لكل GB-month مخزّن | **$12 + 0.05 × S**؛ مثال S=20 يعطي **$13.00** | 3 TB قبل استثناءات المناطق |
| AWS Lightsail Linux، فئة 4 GB، مع IPv4 | 2 vCPU، 4 GB، 80 GB SSD | $24.00 | ضمن الحزمة | لقطات يومية؛ $0.05 لكل GB-month مخزّن | **$24 + 0.05 × S**؛ مثال S=20 يعطي **$25.00** | 4 TB قبل استثناءات المناطق |
| DigitalOcean Basic Regular، فئة 4 GiB | 2 vCPU، 4 GiB، 80 GiB SSD | $24.00 | ضمن Bundled Plan | يومي +30% = $7.20 | **$31.20** | 4,000 GiB صادر |

الأسعار الأساسية وأسعار الإضافات **منشورة**. المجاميع **حسابات مقارنة** وليست عرض فاتورة. **S** هو إجمالي التخزين الفعلي القابل للفوترة للقطات بوحدة GB-month، وليس حجم القرص المخصص ولا حجم كل لقطة مضروبًا آليًا في سبعة. مثال 20 GB افتراض للمقارنة فقط؛ التغيّر اليومي والاحتفاظ يغيران الكلفة. لقطات Lightsail اليومية تحتفظ بأحدث سبع لقطات. مصادر الجدول: [H1–H4، A1–A2، D1–D2] أدناه.

### ما يؤثر في الاختيار

- **Hetzner:** الأقل سعرًا في هذه العينة، لكن صفحة CX23 أظهرت «غير متاح» عند المراجعة. السعر مثبت بجدول تعديل الأسعار الرسمي الساري منذ 15 يونيو 2026؛ توافر الإنشاء يحتاج فحصًا لاحقًا. لا تفترض سعر €2.99 القديم. [H1، H2]
- **Lightsail:** سعر معلن منخفض لفئة 2 GB، لكن المعالج يعمل وفق الأداء الأساسي والاندفاع المؤقت؛ يجب قياس سعة الاندفاع أثناء اختبار الاستمرارية. ليس سعرًا لمعالجين مخصصين يعملان بأقصى حمل طوال الوقت. [A1، A3]
- **DigitalOcean:** النسخ الأسبوعي بدل اليومي يغيّر مجموع فئة 4 GiB إلى **$28.80**؛ الجدول يستخدم النسخ اليومي للمقارنة. Basic يعتمد موارد CPU مشتركة ويتلاءم مع الحمل المتقطع. [D1، D2]
- **النقل:** DigitalOcean يضيف $0.01/GiB للصادر بعد الحصة. Lightsail يحسب الوارد والصادر ضمن الحصة، ويحصل رسوم تجاوز على الصادر فقط؛ بعض مناطق آسيا وساو باولو لها نصف الحصص المعروضة. اختر المنطقة ثم تحقق من سعر تجاوزها. [D3، A1]
- لم تُقَس مدة الاستجابة من السعودية، ولم يُفترَض موقع سعودي لحفظ البيانات. النسخة الاحتياطية في حساب المزود تساعد الاستعادة، لكنها لا تثبت نجاح استعادة F1؛ نفّذ اختبار استعادة مستقلًا لبيانات التطبيق.

**الاختيار المقترح:** إن توفر CX23 في حساب المستخدم فهو مرشح اقتصادي لفحص القبول. إذا تعذر توفره، قارن Lightsail 2 GB للاختبار المحدود و4 GB لهامش أكبر. اختر DigitalOcean 4 GiB إذا كانت أدوات إدارته هي المستخدمة أصلًا. لا تعتمد الترقية أو الإنفاق قبل قرار المستخدم؛ هذه الحزمة لا تنشئ حسابًا أو خادمًا.

## English operational summary

The comparison budgets one Linux VM running the native F1 systemd service with two offline Python worker processes and persistent storage. The service sets `PrivateNetwork=true` and `RestrictAddressFamilies=AF_UNIX`. Including a public IPv4 option in host pricing does not imply internet access from the F1 service. The comparison excludes paid model calls, taxes, currency conversion, external backup storage, domain registration, and additional machines. Two workers on one VM are not host-level high availability.

The 4 GB starting size is a planning judgement, not a measured F1 minimum. Validate RSS, CPU, queue latency, free disk, log growth, and recovery during the 48-hour host acceptance run. For a small workload, a 2 GB plan may suffice. Reassess sizing if heavy tools, browsers, continuous CPU jobs, or local models are introduced.

Published base prices are distinct from calculated totals: Hetzner CX23 totals €7.09/month with IPv4 and daily backups, subject to availability. Lightsail totals $12 or $24 plus actual snapshot storage; $13/$25 examples assume 20 billable GB-month. DigitalOcean 4 GiB totals $31.20 with daily backups, or $28.80 with weekly backups. Billing examples are not caps on an entire cloud account.

No free-trial credits, reserved commitments, or introductory discounts are included. A stop action does not necessarily end resource billing; consult the chosen provider before deleting any resource, and preserve tested backups. No infrastructure was purchased or provisioned for this comparison.

## Official source register

All sources retrieved **2026-12-07**. The source links are the primary evidence; prices and availability can change after this date.

| ID | Source | Supports |
|---|---|---|
| H1 | [Hetzner price adjustment, 15 June 2026](https://docs.hetzner.com/general/infrastructure-and-availability/price-adjustment/) | CX23 EU €5.49/month, €0.0088/hour, excluding IPv4 and VAT. Retrieved through official-domain search; direct page open returned an access error. |
| H2 | [Hetzner cost-optimized cloud](https://www.hetzner.com/cloud/cost-optimized/) | CX23 2 vCPU/4 GB/40 GB, 20 TB EU transfer, currently-unavailable notice. |
| H3 | [Hetzner server overview](https://docs.hetzner.com/cloud/servers/overview/) | IPv4 €0.50/month excluding VAT; IPv6 free. |
| H4 | [Hetzner billing FAQ](https://docs.hetzner.com/cloud/billing/faq/) | Backups 20% of server price, seven slots; resource billing persists while the resource exists. |
| H5 | [Hetzner backups/snapshots overview](https://docs.hetzner.com/cloud/servers/backups-snapshots/overview/) | Daily backups and retention; attached volumes are not included. |
| A1 | [Amazon Lightsail pricing](https://aws.amazon.com/lightsail/pricing/) | Linux IPv4 plan sizes/prices, transfer and regional exceptions. |
| A2 | [Lightsail snapshots FAQ](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-faq-snapshots.html) | $0.05/GB-month, daily automatic snapshots, seven most recent retained. |
| A3 | [Lightsail instance metrics](https://docs.aws.amazon.com/en_en/lightsail/latest/userguide/amazon-lightsail-viewing-instance-health-metrics.html) | Burstable performance and CPU baseline. |
| D1 | [DigitalOcean Droplet pricing](https://www.digitalocean.com/pricing/droplets) | Basic Regular 4 GiB/2 vCPU/80 GiB/$24, included IPv4 for Bundled Plans, transfer. |
| D2 | [DigitalOcean backups pricing](https://docs.digitalocean.com/products/backups/details/pricing/) | Weekly +20%; daily +30%. |
| D3 | [DigitalOcean Droplet billing details](https://docs.digitalocean.com/products/droplets/details/pricing/) | Additional outbound $0.01/GiB. |

Prices intentionally remain in the providers' quoted currencies. Taxes and exchange rates depend on the billing account and payment method.
