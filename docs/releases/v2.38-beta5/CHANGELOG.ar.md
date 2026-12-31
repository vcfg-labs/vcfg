**نسخة تجريبية.** الإصدار المستقر ما زال v2.37.

## مهم: ثبّت هذا التحديث يدويًا
**هذا التحديث لا يصل من تلقاء نفسه.**
1. نزّل `VCFG_v2.38-beta5.pkg` من هذه الصفحة وانسخه إلى ذاكرة USB.
2. على جهاز PS4 افتح: GoldHEN > Debug Settings > Package Installer. اختر الملف.
3. هل يُظهر الجهاز "already installed" (مثبّت بالفعل)؟ اختر **نعم**. إذا لم ينجح ذلك: احذف تطبيق VCFG من الشاشة الرئيسية ثم ثبّت الملف مرة أخرى. ستبقى إعداداتك.
4. **افتح تطبيق VCFG مرة واحدة** وانتظر حتى ترى ألعابك. انتهى. الآن شغّل ألعابك كالمعتاد.
5. **فعّل BinLoader في GoldHEN.** اسمه في الإصدارات الأحدث **Payload Server**: Settings > GoldHEN > Server Settings. يحصل VCFG على الذاكرة من خلاله. إذا كان متوقفًا يعرض VCFG الآن نافذة. تظهر النافذة مع أن الخيار مفعّل؟ أوقفه ثم فعّله من جديد.

## تجريبي: FG للألعاب التي لا تترك ذاكرة حرة
بعض الألعاب تأخذ كل ذاكرة الفيديو عند بدء التشغيل، لذلك لم يجد FG مكانًا لصورته وبقي متوقفًا. تجرّب Beta5 طرقًا جديدة: داخل ذاكرة العرض الخاصة باللعبة، وفي ذاكرة حجزتها اللعبة لكنها لا تستخدمها. بعد أي انهيار يوقف نفسه لهذه اللعبة.

**يرجى تفعيل FG في هذه الألعاب وإرسال السجل إلينا، سواء نجح أم لا:**

الأرجح أن تعمل:
- CUSA07022 Fortnite
- CUSA08308 Detroit: Become Human
- CUSA12779 Little Nightmares II
- CUSA12824 Hogwarts Legacy
- CUSA13055 Little Nightmares II
- CUSA13152 The Sinking City
- CUSA14650 The Ascent (PS4 Pro)
- CUSA14655 Dragon Ball Z: Kakarot
- CUSA14835 Dragon Ball Z: Kakarot
- CUSA14925 Bus Simulator 21
- CUSA18886 Sackboy: A Big Adventure (PS4 Pro)
- CUSA19608 Police Simulator: Patrol Officers
- CUSA23978 Life is Strange Remastered
- CUSA24853 Kena: Bridge of Spirits
- CUSA24899 Stray
- CUSA26613 Grand Theft Auto III - The Definitive Edition
- CUSA26615 Grand Theft Auto: Vice City - The Definitive Edition
- CUSA26619 Grand Theft Auto: San Andreas - The Definitive Edition
- CUSA27090 Observer: System Redux
- CUSA30959 Fobia - St. Dinfna Hotel
- CUSA33346 Stray Souls
- CUSA35016 Sonic Racing: CrossWorlds
- CUSA36847 Lies of P
- CUSA37321 Atomic Heart
- CUSA37522 Persona 3 Reload

على الأرجح لا تعمل بعد، لكننا نريد السجلات على أي حال:
- CUSA08025 Borderlands 3
- CUSA12529 Star Wars Jedi: Fallen Order

هل الصورة معطوبة في إحدى هذه الألعاب؟ أوقف FG فيها.

## صورة أنقى: متجهات الحركة الخاصة باللعبة
- جديد: The Crew 2 وThe Last of Us Part II وUncharted 4 وResident Evil 2 وResident Evil 4.
- Elden Ring: أنقى بكثير عندما تتحرك الكاميرا إلى الأعلى والأسفل. Sekiro: الإصلاح نفسه، وأنقى أيضًا.
- بعد التحديث يبحث VCFG مرة أخرى. فقط العب وأدر الكاميرا: عادةً يستغرق الأمر ثواني لا دقائق. الرسالة "vectors confirmed and saved" تخبرك بأن البحث انتهى.
- لم يعد الماء أو المطر أو النار يوقف المتجهات التي تعمل.

## إطارات أكثر
- **120 Hz: اللعبة الخفيفة بما يكفي تعمل الآن عند 120 FPS حقيقية**، كل الإطارات من اللعبة نفسها، دون توليد الإطارات. تحتاج إلى شاشة 100 / 120 Hz: اضبط 120 Hz و FPS lock 120. إذا كانت اللعبة تعمل بسرعة زائدة، فاضبطه على 60.
- Force FG عند 60 Hz: اللعبة التي تعمل بين 35 و57 fps تحتفظ بإطاراتها، ويملأ VCFG الفجوات حتى 60.
- أُصلحت عدة حالات كان انتظارنا نحن فيها يكلّف إطارات. إذا كانت لعبة ما زالت تهبط من 30 إلى 20 مع تفعيل FG، فيرجى إرسال السجل.

## انهيارات أقل وإنذارات خاطئة أقل
- لعبة Uncharted 4 تعمل الآن مع توليد الإطارات.
- لم تعد Horizon Zero Dawn تنهار عند بدء مقطع فيديو. كان عدادنا يأخذ آخر ذاكرة للعبة.
- جهاز PS4 Pro: لا مزيد من التجمّد أو الشاشة السوداء بعد بدء التشغيل مباشرة عندما لم يكن هناك مكان لصورتنا.
- إغلاق اللعبة مبكرًا، أو فشل تجربة حجم رسم أصغر، لم يعد يوقف FG أو 120 Hz لهذه اللعبة.

## التطبيق والقائمة
- عدّاد جديد: إطارات اللعبة نفسها، ودقتها، والدقة التي تُكبَّر إليها.
- تبويب جديد **05 CHECK-UP**: كيف جرى آخر تشغيل للعبة، وما الذي ينبغي تغييره.
- يمكن إيقاف الإشعارات. TURN OFF يُبقي إعداداتك.
- أسماء جديدة: "FG version" صار الآن "FG mode" (L3 = Quality، و2.37 = Performance)، و"Render scale" صار "Upscaling".

## مشاكل معروفة
- The Last of Us Part II: في أثقل المشاهد تُترك بعض الإطارات المولَّدة، لأن اللعبة نفسها تشغل GPU بالكامل. "Upscaling" لا يعمل في هذه اللعبة: اتركه متوقفًا.
- The Crew 2: تبدو أسهم المسار والتسميات مزدوجة أثناء القيادة.
- يستريح FG حيث تهبط اللعبة نفسها إلى أقل من 25 fps.
- Resident Evil 2: حيث تعمل من تلقاء نفسها أسرع من نحو 40 fps، يبقى FG متوقفًا. Force FG يشغّله.
- Ghost of Tsushima: قد تنهار اللعبة مع "Upscaling". إذا حدث ذلك، اترك "Upscaling" متوقفًا.
- Death Stranding: قد تنهار اللعبة بعد بعض الوقت مع توليد الإطارات. الإصلاح مخطط له في الإصدار التجريبي القادم.

## تم اختباره
PS4 Slim: ‏25 تشغيلًا لـ18 لعبة، وPS4 Pro: ‏3 ألعاب لُعبت و1 حتى قائمتها: دون أي انهيار. 120 Hz على Slim فقط.
