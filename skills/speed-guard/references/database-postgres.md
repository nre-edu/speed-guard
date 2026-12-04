# Postgres وSupabase

اقرأ هذا المرجع إذا كان المشروع على Postgres أو Supabase، أو يستخدم Prisma أو Drizzle أو `pg` مع Postgres. الأمثلة من نظام دعم فني: جدول `tickets` (التذاكر) وجدول `ticket_replies` (الردود) وجدول `agents` (الموظفون).

## الفهارس
**Postgres لا ينشئ فهرسًا تلقائيًا لعمود المفتاح الأجنبي.** كتابة `references agents(id)` تحمي صحة البيانات، لكنها لا تسرّع البحث. أضف الفهرس بنفسك:

```sql
-- supabase/migrations/20261204_tickets_indexes.sql
create index if not exists ticket_replies_ticket_id_idx
  on public.ticket_replies (ticket_id);

-- الشاشة الأكثر استخدامًا: تذاكر موظف بعينه مرتبة بالأحدث
create index if not exists tickets_agent_recent_idx
  on public.tickets (assigned_agent_id, updated_at desc, id desc);
```

- **أعمدة RLS:** سياسة مثل `using (customer_id = auth.uid())` تُقيَّم على كل صف يُقرأ. بلا فهرس على `customer_id` يصبح كل استعلام على الجدول مسحًا كاملًا.
- **قيمة نادرة:** بدل فهرس على عمود حالة له قيم قليلة، استخدم فهرسًا جزئيًا (نامٍ فأعلى):
  ```sql
  create index tickets_open_idx on public.tickets (created_at) where status = 'open';
  ```
- **جدول كبير في الإنتاج:** `create index concurrently …` لا يقفل الكتابة، لكنه لا يعمل داخل transaction. ضعه في ملف migration مستقل، وتأكد كيف تتعامل أداة الـ migrations معه.
- **Prisma:** `@@index([assignedAgentId, updatedAt(sort: Desc)])` داخل الـ model. **Drizzle:** `index('tickets_agent_recent_idx').on(t.assignedAgentId, t.updatedAt)` في إعدادات الجدول. راجع صيغة الإصدار المثبّت.

## الاستعلام داخل الحلقة
```ts
// ❌ استعلام للتذاكر ثم استعلام لكل تذكرة لجلب اسم الموظف: 1 + N
const { data: tickets } = await supabase.from('tickets').select('id, subject, assigned_agent_id').limit(20)
for (const t of tickets ?? []) {
  const { data: agent } = await supabase.from('agents').select('name').eq('id', t.assigned_agent_id).single()
}

// ✅ استعلام واحد بعلاقة متداخلة وأعمدة محددة
const { data: tickets } = await supabase
  .from('tickets')
  .select('id, subject, status, updated_at, agent:agents(id, name)')
  .eq('status', 'open')
  .order('updated_at', { ascending: false })
  .order('id', { ascending: false })
  .limit(20)
```
- **Prisma:** `prisma.ticket.findMany({ take: 20, select: { id: true, subject: true, agent: { select: { name: true } } } })`.
- **Drizzle:** `db.query.tickets.findMany({ limit: 20, with: { agent: { columns: { name: true } } } })`.
- **في الواجهة:** مكوّن `<TicketRow>` يجلب بيانات موظفه بنفسه هو الخطأ نفسه بشكل آخر. اجلب في المكوّن الأب ومرّر البيانات للأبناء.
- **العدّ لكل صف** (عدد الردود): علاقة مع `count` في الاستعلام نفسه (`ticket_replies(count)`) أو عمود عدّاد يُحدَّث بـ trigger (نامٍ فأعلى).

## التقسيم إلى صفحات
**بالإزاحة (لوحات الإدارة والجداول الصغيرة):** `.range(40, 59)` مع ترتيب ثابت.

**بالمؤشر (الخلاصات والتمرير اللانهائي والجداول الكبيرة):** الواجهة ترسل قيمتي آخر صف رأته، والخادم يكمل بعدهما:
```ts
type Cursor = { updated_at: string; id: number }

async function nextTickets(agentId: string, cursor?: Cursor) {
  let q = supabase
    .from('tickets')
    .select('id, subject, updated_at')
    .eq('assigned_agent_id', agentId)
    .order('updated_at', { ascending: false })
    .order('id', { ascending: false })
    .limit(20)
  if (cursor) {
    // التاريخ بين علامتي تنصيص لأنه يحوي ':' و'+'
    q = q.or(`updated_at.lt."${cursor.updated_at}",and(updated_at.eq."${cursor.updated_at}",id.lt.${cursor.id})`)
  }
  return q
}
```
بـ SQL مباشر:
```sql
select id, subject, updated_at from tickets
 where assigned_agent_id = $1
   and (updated_at, id) < ($2, $3)
 order by updated_at desc, id desc
 limit 20;
```
الفهرس `tickets_agent_recent_idx` أعلاه يخدم الاستعلامين بالضبط.

- **العدد الكلي:** `{ count: 'exact' }` على جدول كبير مكلف في كل عرض. استخدم `{ count: 'estimated' }` أو زر «عرض المزيد» بلا رقم.
- **البحث النصي:** `ilike '%كلمة%'` لا يستفيد من فهرس B-tree عادي. للنامي فأعلى: امتداد `pg_trgm` مع فهرس GIN، أو بحث نصي كامل (`tsvector` + GIN).

## التحقق
- `explain analyze select …`: ظهور `Seq Scan` على جدول كبير يعني فهرسًا ناقصًا. قارن الزمن قبل الفهرس وبعده.
- لوحة Supabase: Performance Advisor وIndex Advisor. وللنامي فأعلى: `pg_stat_statements` لمعرفة أكثر الاستعلامات استهلاكًا.
- عدد الاستعلامات في الصفحة (سجلات الخادم أو تبويب Network) يجب ألا يزيد بزيادة الصفوف المعروضة.
- الدوال serverless التي تفتح اتصالات كثيرة تحتاج Supabase pooler أو PgBouncer (نامٍ فأعلى).
