# التثبيت والتشغيل والاستعادة

## 1. حدد المضيف قبل التطبيق

الأوامر هنا للمشغل على خادم يملكه أو صرّح به المالك. لا تنشئ الحزمة خادمًا ولا تشتري اشتراكًا. تأكد من وجود نسخة خاصة من بيانات المضيف وإمكانية الدخول من console المزود قبل تدريبات إعادة الإقلاع والشبكة.

راجع `README_AR.md` والمتطلبات. أبقِ `/opt/f1/hub` checkout حقيقيًا مملوكًا لـroot، بفرع detached عند `c3055ab0234bc19c8510acffc8cf71811538ecfc`، ولا تستخدم symlink لهذا المسار. لا تمنح `f1` صلاحية تعديل المصدر. الحالة في `/var/lib/f1-runtime` خارج Git، على قرص محلي.

المثبّت يفحص 1,160 ملفًا متتبعًا مقابل Git objects عند SHA المطلوب، ويرفض الملفات غير المتتبعة. `source_guard` وقت بدء الخدمة يفحص سبعة ملفات للمصدر التشغيلي. أدوات snapshot وsampler تفحص ملفات مسار noop الثلاثة. هذه فحوص هوية محددة وليست إعادة اعتماد لكل تكامل في المركز.

## 2. تحضير قابل للمراجعة

```bash
sha256sum -c MANIFEST.sha256
sudo bash tools/fetch-source.sh /opt/f1/hub
sudo /usr/bin/python3 -B tools/install.py --source /opt/f1/hub
```

التنزيل يتصل بمستودع GitHub المحدد فقط، ويقارن الوسم بـSHA ثابت قبل checkout. التخطيط والتثبيت لا ينزّلان حزمًا أو موارد ولا يتصلان بالمزود. Git القديم الذي لا يدعم `--no-lazy-fetch` يُرفض؛ حدّثه عبر مسار إدارة النظام المعتمد، ولا تحذف هذا القيد لإجبار الفحص.

لإنشاء شجرة ملفات اختبارية محليًا دون مستخدم نظام أو خدمة:

```bash
python3 -B tools/install.py --source /absolute/pinned/checkout \
  --stage-dir /absolute/new/staging-directory
```

`--stage-dir` يجب أن يكون جديدًا. الوحدات داخله تستهدف مسارات الإنتاج المقصودة لكنها لا تُشغَّل.

## 3. التطبيق على المضيف المصرح به

```bash
sudo /usr/bin/python3 -B tools/install.py --source /opt/f1/hub --apply --start
sudo systemctl is-active f1-runtime.service
sudo systemctl is-enabled f1-runtime.service
sudo -u f1 bash /opt/f1/ops/tools/f1ctl.sh status --json
sudo -u f1 bash /opt/f1/ops/tools/f1ctl.sh enqueue-noop --id installation-check-001
```

كرر status حتى تنتهي المهمة. `--apply` وحده يثبّت الملفات ولا يفعّل الخدمة. `--apply --start` يفعّل runtime ومؤقت الحالة فقط. باقي الخدمات اختيارية. لا يبدأ المثبّت inference أو Codex أو Claude أو Context7.

يرفض المثبّت أي مسار أدوات أو وحدة موجودة، أو أي مجلد حالة/أدلة/نسخ سابق غير فارغ. عند الرفض لا تحذف البيانات لتجاوز الفحص: وثّق النسخة السابقة، انسخها، وخطط لتبنّيها أو ترقيتها منفصلًا. إذا فشل التثبيت بعد بعض الكتابة فإنه يعلن احتمال وجود ملفات جزئية؛ راجعها قبل إعادة المحاولة. لا يزيلها تلقائيًا.

## 4. التشغيل اليومي

```bash
sudo -u f1 bash /opt/f1/ops/tools/f1ctl.sh status --watch 5
sudo -u f1 bash /opt/f1/ops/tools/f1ctl.sh snapshot
sudo -u f1 bash /opt/f1/ops/tools/f1ctl.sh dashboard
sudo journalctl -u f1-runtime.service --since '1 hour ago' --no-pager
sudo systemctl --failed
```

الحالة واللوحة لا تعرض حمولات المهام. لكن ملف النسخ الاحتياطي يحتوي بيانات المهام كاملة؛ حافظ على خصوصيته. أمر status الأصلي يفتح معاملات SQLite قابلة للكتابة، لذا يُعد watch وsnapshot وsampler من الكتّاب الذين يجب إيقافهم قبل تبديل الحالة.

راقب أيضًا المساحة الحرة وحجم `runtime.db` وWAL وملفات الأدلة. runtime 0.2.3 لا يتضمن سياسة حذف تلقائي للمهام/الأحداث التاريخية؛ لا تُقدَّم الحزمة كحل احتفاظ لا نهائي. السعة السباعية تخص عدد النسخ المجدولة فقط، وليست حدًا لحجم قاعدة البيانات. سجّل نمو القرص وذاكرة المجموعة وCPU خلال اختبار 48 ساعة قبل تثبيت سياسة الاحتفاظ.

عند سلسلة انهيارات، وحدة الحزمة تحد التشغيل بـ20 محاولة خلال 120 ثانية. هذا يحمي من حلقة فشل غير محدودة؛ أصلح السبب ثم:

```bash
sudo systemctl reset-failed f1-runtime.service
sudo systemctl start f1-runtime.service
```

لا تستخدم reset-failed لإخفاء خطأ المصدر أو نفاد القرص. خروج العملية بصورة طبيعية أو انهيارها يدفع `Restart=always` لإعادتها؛ الإيقاف المتعمد عبر `systemctl stop` يبقيها متوقفة.

## 5. نسخة متسقة وفحصها

```bash
sudo -u f1 bash /opt/f1/ops/tools/f1ctl.sh backup
```

احتفظ بالمسار الذي تعيده الأداة، ثم عيّنه بدل النص التالي:

```bash
F1_BACKUP='REPLACE_WITH_BACKUP_ABSOLUTE_PATH'
sudo -u f1 /usr/bin/python3 -B /opt/f1/ops/tools/f1ops.py \
  verify-backup --backup "$F1_BACKUP"
```

تستخدم الأداة `sqlite3.Connection.backup` لتضمين التغييرات الملتزمة من WAL، ثم تتحقق من integrity/schema/عدد الصفوف والحجم وSHA256. لا تنسخ `runtime.db` مباشرة أثناء الخدمة. النسخ على المضيف نفسه يحمي من خطأ منطقي أو تبديل ملف، لكنه لا يحمي من فقد القرص؛ صدّر نسخة عبر وجهة خاصة مصرح بها قبل الاعتماد على التعافي الكامل.

النسخ اليومي اختياري بعد تجربة استعادة:

```bash
sudo systemctl enable --now f1-backup.timer
sudo systemctl list-timers f1-backup.timer
```

المؤقت يستخدم توقيت المضيف ونافذة عشوائية حتى 10 دقائق. ينشئ حتى سبع نسخ في `/var/lib/f1-backups`، ثم تَفشل إضافة النسخة الثامنة دون حذف. أرشف وتحقق من النسخ القديمة، ثم أدِر السعة صراحةً. راقب `f1-backup.service`؛ لا توجد رسالة بريد أو تنبيه خارجي مُعدّ مسبقًا.

## 6. تجربة استعادة معزولة على المضيف

```bash
sudo install -d -o f1 -g f1 -m 0700 /var/lib/f1-restore
sudo -u f1 /usr/bin/python3 -B /opt/f1/ops/tools/f1ops.py \
  restore --backup "$F1_BACKUP" --destination /var/lib/f1-restore/candidate
```

يجب ألا يوجد candidate قبل الأمر. لا يستبدل restore الحالة الحالية أو يبدأ عمليات. افحص النتائج والصلاحيات 0700/0600. مع المعالجات الأصلية المحلية فقط يمكن تشغيل عامل واحد على candidate لتأكيد معالجة المهام المعلقة؛ لا تفعل ذلك مع مهام آثار خارجية دون مصالحة مسبقة ومفاتيح idempotency. قد تعيد لقطة قديمة تنفيذ عمل أُنجز بعد وقت النسخ.

## 7. تنشيط الحالة المستعادة بعد حادث حقيقي

1. احفظ أثر الحادث وأوقات الإيقاف، وأوقف أي `status --watch` يدوي وأي كاتب خارج systemd.
2. أوقف مؤقتات الحالة والنسخ والخدمات والجامع، ثم runtime:

```bash
sudo systemctl stop f1-snapshot.timer f1-backup.timer
sudo systemctl stop f1-snapshot.service f1-backup.service f1-soak.service f1-runtime.service
sudo systemctl is-active f1-runtime.service f1-soak.service
```

توقّع inactive؛ تأكد من خلو القاعدة من كل عملية فاتحة عبر أدوات المضيف. احتفظ بنسخة متسقة من الحالة الأخيرة إن أمكن. لا تنفّذ أوامر الكتابة مع استمرار كاتب.

3. بعد فحص candidate، انقل الحالة السابقة كاملة بدل حذف ملفات WAL منفردة. `F1_OLD_STATE` مسار جديد لا وجود له:

```bash
F1_OLD_STATE="/var/lib/f1-runtime-before-$(date -u +%Y%m%dT%H%M%SZ)"
test ! -e "$F1_OLD_STATE"
sudo mv -- /var/lib/f1-runtime "$F1_OLD_STATE"
sudo mv -- /var/lib/f1-restore/candidate /var/lib/f1-runtime
sudo chown -R f1:f1 /var/lib/f1-runtime
sudo chmod 0700 /var/lib/f1-runtime
sudo systemctl start f1-runtime.service
sudo -u f1 bash /opt/f1/ops/tools/f1ctl.sh status --json
```

4. راقب انتهاء التأجيرات القديمة ونجاح المهمة الاصطناعية، ثم أعد مؤقت الحالة والنسخ. احتفظ بالحالة السابقة حتى قبول الاستعادة. إذا فشلت الاستعادة، أوقف كل الكتّاب وأعد تسمية المجلدين بالعكس؛ لا تستبدل قاعدة حية.
5. لا توصل سجل soak القديم بقاعدة بيانات أقدم. أرشف مجلد الأدلة القديم وابدأ تجربة جديدة عند الحاجة إلى قبول كامل. احسب RPO من وقت النسخة والمهام بعدها؛ لا تدّع صفر فقد دون سجل مصدر خارجي يثبت ذلك.

## مصادر العقود الفنية

- [خدمة F1 الأصلية](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/blob/c3055ab0234bc19c8510acffc8cf71811538ecfc/deploy/f1-runtime/f1-runtime.service)
- [runtime.py وشرح at-least-once وحدود الساعة](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/blob/c3055ab0234bc19c8510acffc8cf71811538ecfc/engineering_os/runtime.py)
- [systemd.exec](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html)
- [Git 2.48 — no-lazy-fetch](https://git-scm.com/docs/git/2.48.0)
- [Python 3.12 SQLite backup](https://docs.python.org/3.12/library/sqlite3.html#sqlite3.Connection.backup)
