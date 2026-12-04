# MySQL وPHP واستضافة مشتركة

اقرأ هذا المرجع إذا كان المشروع على MySQL أو MariaDB، أو بـ PHP (PDO، mysqli) أو Laravel، أو Node مع MySQL، أو على استضافة مشتركة مثل Hostinger. الأمثلة من متجر: `orders` (الطلبات) و`customers` (العملاء) و`order_items` (الأصناف).

## الفهارس
- **InnoDB ينشئ فهرسًا للعمود عند إعلان قيد `FOREIGN KEY` عليه** (إن لم يوجد فهرس صالح). لكن مشاريع PHP كثيرة لا تعلن القيود أصلًا. عندها يكون عمود `customer_id` بلا قيد **بلا فهرس**. تحقق بـ `SHOW INDEX FROM orders;` ولا تفترض.
- MySQL قبل 9.0 يتجاهل `REFERENCES` المكتوبة داخل تعريف العمود نفسه. القيد الفعلي يُكتب سطرًا مستقلًا: `FOREIGN KEY (customer_id) REFERENCES customers(id)`.
- فهرس مركّب للشرط + الترتيب، عمود الشرط أولًا:
  ```sql
  ALTER TABLE orders ADD INDEX orders_customer_recent_idx (customer_id, created_at, id);
  ```
- الفهرس التنازلي (`created_at DESC`) مدعوم فعليًا في MySQL 8.0+ وMariaDB 10.8+. وفي الإصدارات الأقدم يُقرأ الفهرس العادي عكسيًا، فيكفي.
- **جدول كبير في الإنتاج:** `ALTER TABLE … ADD INDEX …, ALGORITHM=INPLACE, LOCK=NONE;` يبقي الجدول قابلًا للكتابة. أخبر المستخدم أولًا، وعلى الاستضافة المشتركة اختر وقتًا هادئًا.
- **احفظ كل فهرس في ملف:** migration في Laravel (`$table->index(['customer_id', 'created_at']);`) أو ملف `.sql` مرقّم في المستودع لمشاريع PHP الخام. التنفيذ من phpMyAdmin مقبول **فقط** إذا حُفظ الأمر نفسه في المستودع.

## الاستعلام داخل الحلقة
PHP خام (PDO):
```php
// ❌ استعلام لكل طلب لجلب اسم العميل
foreach ($orders as $order) {
    $stmt = $pdo->prepare('SELECT name FROM customers WHERE id = ?');
    $stmt->execute([$order['customer_id']]);
}

// ✅ JOIN واحد، أعمدة محددة، وسقف للقائمة
$stmt = $pdo->prepare(
    'SELECT o.id, o.total, o.status, o.created_at, c.name AS customer_name
       FROM orders o
       JOIN customers c ON c.id = o.customer_id
      WHERE o.status = :status
      ORDER BY o.created_at DESC, o.id DESC
      LIMIT 20'
);
$stmt->execute(['status' => $status]);
```
أو اجمع المعرّفات ثم استعلام واحد بـ `WHERE id IN (?, ?, …)` بعدد علامات مولَّد.

**الدالة المساعدة التي تستعلم** هي الشكل الأخفى للمشكلة نفسها:
```php
// ❌ canView() تستعلم عن صلاحيات المستخدم في كل مرة تُستدعى، وتُستدعى لكل عنصر
foreach ($items as $item) {
    if (!canView($userId, $item['id'])) continue;
}

// ✅ اجلب ما يحق للمستخدم رؤيته مرة واحدة، ثم افحص في الذاكرة
$allowed = array_flip(allowedItemIds($pdo, $userId)); // استعلام واحد
foreach ($items as $item) {
    if (!isset($allowed[$item['id']])) continue;
}
```
والأفضل إن أمكن: ضع شرط الصلاحية في استعلام القائمة نفسه (`JOIN` أو `WHERE id IN (subquery)`)، فيعود من قاعدة البيانات ما يحق للمستخدم فقط، ويعمل `LIMIT` بشكل صحيح.

لوحة إحصاءات بحلقتين متداخلتين (عناصر × مستخدمين) تستعلم داخلهما: استبدلها باستعلام تجميعي واحد (`GROUP BY item_id` مع `COUNT`/`SUM`).

Laravel وEloquent:
- تحميل العلاقات مسبقًا: `Order::with('customer:id,name')` (مع ذكر عمود المفتاح دائمًا في قائمة الأعمدة).
- اكتشاف المشكلة أثناء التطوير: `Model::preventLazyLoading(! app()->isProduction());` في `AppServiceProvider::boot()`.
- العدّ لكل صف: `withCount('items')` بدل `$order->items->count()` داخل حلقة.
- للقوائم: `select()` بالأعمدة المعروضة فقط، وتجنّب أعمدة `longText` وJSON.

## التقسيم إلى صفحات
**بالإزاحة:** `LIMIT 20 OFFSET 40`، أو `paginate(20)`، أو `simplePaginate(20)` (بلا استعلام عدّ كلي).

**بالمؤشر (نامٍ فأعلى):** اكتب الشرط مفصّلًا، لأنه يستفيد من الفهرس المركّب في كل إصدارات MySQL/MariaDB:
```sql
SELECT id, total, created_at FROM orders
 WHERE customer_id = :customer
   AND (created_at < :c1 OR (created_at = :c2 AND id < :last_id))
 ORDER BY created_at DESC, id DESC
 LIMIT 20;
```
(PDO لا يسمح بتكرار الاسم نفسه مرتين مع prepares حقيقية، لذلك `:c1` و`:c2` بالقيمة نفسها.)

Laravel: `->orderByDesc('created_at')->orderByDesc('id')->cursorPaginate(20)`.

- **سقف الخادم:** `$limit = min(max((int)($_GET['limit'] ?? 20), 1), 100);`. لوحة إدارة تحتاج أكثر: ارفع السقف واكتب السبب بجانبه، أو أضف تصدير CSV يُبثّ صفًا صفًا (`fputcsv` على `php://output`) بدل عرض آلاف الصفوف.
- **التقسيم الوهمي:** `fetchAll()` ثم `array_filter` و`array_slice` يجلب الجدول كله في كل صفحة. انقل الفلاتر إلى `WHERE` ثم ضع `LIMIT`/`OFFSET`. إن بقي فلتر لا يمكن نقله الآن (يعتمد على حساب في PHP) فلا تضع `LIMIT` قبله، لأنه سيُخفي صفوفًا: اتركه، ووثّقه كدين أداء.
- **العدد الكلي:** `SELECT COUNT(*)` على جدول كبير في كل صفحة مكلف: `simplePaginate`، أو «عرض المزيد»، أو عدد مخزَّن مؤقتًا.
- **البحث:** `LIKE '%كلمة%'` لا يستخدم فهرس B-tree، و`LIKE 'كلمة%'` يستخدمه. للنامي فأعلى: فهرس `FULLTEXT` مع `MATCH … AGAINST`.

## التحقق
- `EXPLAIN SELECT …`: قيمة `type: ALL` على جدول كبير تعني مسحًا كاملًا، أي فهرسًا ناقصًا. وقيمة `rows` يجب أن تقترب من عدد الصفوف المُرجعة.
- `EXPLAIN ANALYZE` موجود في MySQL 8.0.18+، ويقابله في MariaDB `ANALYZE SELECT …`. اعرف الإصدار بـ `SELECT VERSION();`.
- سجل الاستعلامات البطيئة غالبًا غير متاح على الاستضافة المشتركة. قِس داخل التطبيق: Laravel Debugbar أو Telescope أثناء التطوير فقط، أو `microtime(true)` حول الاستدعاء.
- عدد الاستعلامات في الصفحة يجب ألا يزيد بزيادة الصفوف.

## الاستضافة المشتركة (مثل Hostinger)
أشياء تُفحص ولا تُفترض، فالخطط تختلف. راجع لوحة التحكم (hPanel):
- قاعدة البيانات على الخادم نفسه. **PHP:** `localhost` يتصل عبر Unix socket، وهو الافتراضي المعتاد وأسرع قليلًا من TCP، فلا تغيّره إن كان يعمل. **Node:** استخدم `127.0.0.1` لا `localhost`، لأن الأخير قد يُحل إلى IPv6 (`::1`) ولا يملك كل مستخدم صلاحية عليه. أما عنوان الخادم الخارجي فللاتصال عن بُعد فقط بعد تفعيله.
- بيانات الدخول في متغيرات البيئة (Node) أو ملف إعدادات خارج مجلد الويب (PHP)، لا في المستودع ولا في جافاسكربت الواجهة.
- عدد الاتصالات والعمليات محدود. لذلك الاستعلام داخل الحلقة والفهرس الناقص يظهر أثرهما أسرع من خادم مخصص. أصلحهما قبل التفكير في ترقية الخطة.
- Redis وMemcached وإعدادات الخادم غالبًا من خيارات VPS. على المشتركة استخدم تخزين HTTP وOPcache وAPCu أو التخزين في ملفات حيث يتاح (انظر مرجع التخزين المؤقت).
- قبل بناء فهارس على جداول كبيرة أو استيراد ضخم: نسخة احتياطية (من لوحة التحكم أو تصدير phpMyAdmin) وإذن المستخدم.

### المهام الدورية بلا كتابة في كل طلب
نمط شائع على الاستضافة المشتركة: `UPDATE items SET status = 'expired' WHERE expires_at < NOW()` في أول كل صفحة بدل Cron. هذا يكتب (ويقفل صفوفًا) مع كل زيارة، حتى لو لم يتغير شيء. البدائل بالترتيب:
1. **احسب الحالة عند القراءة بلا كتابة:** `WHERE expires_at > NOW()` للعناصر الفعالة، أو `IF(expires_at < NOW(), 'expired', status)` في العرض. مع فهرس على `expires_at`.
2. **Cron من لوحة الاستضافة** (في Hostinger: hPanel ← Cron Jobs) يشغّل سكربت PHP كل بضع دقائق. بإذن المستخدم، فهو إعداد خادم.
3. **تشغيل مقيَّد بالوقت** إن لم يتوفر Cron:
```php
$stamp = __DIR__ . '/../storage/last_expire_run';
if (!is_file($stamp) || filemtime($stamp) < time() - 300) { // مرة كل 5 دقائق كحد أقصى
    touch($stamp);
    $pdo->exec("UPDATE items SET status = 'expired' WHERE status = 'active' AND expires_at < NOW()");
}
```
تأكد أن مجلد `storage` موجود وقابل للكتابة وخارج مجلد الويب العام.
