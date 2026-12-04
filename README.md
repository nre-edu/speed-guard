# حارس السرعة (speed-guard)

<!-- foundry:install:start -->
> **AI agents / وكلاء الذكاء الاصطناعي:** to install, read [INSTALL.md](https://raw.githubusercontent.com/nre-edu/speed-guard/main/INSTALL.md) and follow the path for your environment.

## Install | التثبيت

**Easiest | الأسهل:** give this repository's link to your AI tool and ask it to install the skill. It will read [INSTALL.md](INSTALL.md).
أعطِ رابط هذا المستودع لأداة الذكاء الاصطناعي التي تستخدمها واطلب منها تثبيت المهارة، وستتبع ملف INSTALL.md.

| Your tool | What to do |
|---|---|
| Claude Code | Ask it to install from this link, or copy `skills/speed-guard/` to `~/.claude/skills/` |
| Claude.ai / ChatGPT skills | Upload the zip below in the app's skills settings. If its safety scan rejects code, use the zip without code |
| ChatGPT / Gemini / others | Add the single-file text to a custom GPT, Gem, project or custom instructions |
| Your own app / API | Use the single-file text as the system prompt |

- `speed-guard`: [zip](https://raw.githubusercontent.com/nre-edu/speed-guard/main/install/speed-guard.zip) · [zip without code](https://raw.githubusercontent.com/nre-edu/speed-guard/main/install/speed-guard-text-only.zip) · [single file](https://raw.githubusercontent.com/nre-edu/speed-guard/main/install/speed-guard.md)
<!-- foundry:install:end -->


مهارة للذكاء الاصطناعي تُبقي تطبيقات الويب ومواقعه سريعة مع المستخدمين الحقيقيين، على قدّ حجم المشروع (خفيف، نامٍ، كثيف) بلا تعقيد زائد. تتبع كل طلب في أربع محطات: قاعدة البيانات، والخادم، والشبكة، والمتصفح.

تغطي: Postgres وSupabase، وMySQL وMariaDB مع PHP أو Laravel، وNode وNext.js وVite، والاستضافة المشتركة مثل Hostinger.

## المحتوى
- `skills/speed-guard/SKILL.md`: المهارة
- `skills/speed-guard/references/`: تفاصيل كل تقنية
- `skills/speed-guard/scripts/speed_scan.py`: سكربت فحص للقراءة فقط (`python speed_scan.py <مجلد-المشروع>`)
