/* QuizForge UI localisation (source-English dictionary + DOM translator). */
(function(){
  const KEYS = ["Create", "Study", "Explore", "Home", "Dashboard", "Settings", "Sign In", "Log out", "Free, no ads", "Try a quiz", "Make a quiz", "Resources", "Legal", "Company", "Help Center", "Blogs", "Tutorials", "Terms of Service", "Privacy Policy", "Cookies Policy", "About", "Contact", "Getting started", "Onboarding tutorial", "Replay tutorial", "Profile", "Appearance", "Dark Mode", "Voice", "Language", "Next", "Back", "Skip", "Finish", "Past Papers", "Whiteboard"];
  const LANGS = [{"code": "en", "native": "English", "english": "English", "rtl": false}, {"code": "es", "native": "Español", "english": "Spanish", "rtl": false}, {"code": "fr", "native": "Français", "english": "French", "rtl": false}, {"code": "it", "native": "Italiano", "english": "Italian", "rtl": false}, {"code": "de", "native": "Deutsch", "english": "German", "rtl": false}, {"code": "ga", "native": "Gaeilge", "english": "Irish", "rtl": false}, {"code": "pt", "native": "Português", "english": "Portuguese", "rtl": false}, {"code": "nl", "native": "Nederlands", "english": "Dutch", "rtl": false}, {"code": "pl", "native": "Polski", "english": "Polish", "rtl": false}, {"code": "ru", "native": "Русский", "english": "Russian", "rtl": false}, {"code": "uk", "native": "Українська", "english": "Ukrainian", "rtl": false}, {"code": "ar", "native": "العربية", "english": "Arabic", "rtl": true}, {"code": "ur", "native": "اردو", "english": "Urdu", "rtl": true}, {"code": "ps", "native": "پښتو", "english": "Pashto", "rtl": true}, {"code": "fa", "native": "فارسی", "english": "Persian", "rtl": true}, {"code": "hi", "native": "हिन्दी", "english": "Hindi", "rtl": false}, {"code": "bn", "native": "বাংলা", "english": "Bengali", "rtl": false}, {"code": "zh", "native": "中文", "english": "Chinese", "rtl": false}, {"code": "ja", "native": "日本語", "english": "Japanese", "rtl": false}, {"code": "ko", "native": "한국어", "english": "Korean", "rtl": false}, {"code": "id", "native": "Bahasa Indonesia", "english": "Indonesian", "rtl": false}, {"code": "ms", "native": "Bahasa Melayu", "english": "Malay", "rtl": false}, {"code": "tr", "native": "Türkçe", "english": "Turkish", "rtl": false}, {"code": "vi", "native": "Tiếng Việt", "english": "Vietnamese", "rtl": false}];
  const DATA = {"es": ["Crear", "Estudiar", "Explorar", "Inicio", "Panel", "Ajustes", "Iniciar sesión", "Cerrar sesión", "Gratis, sin anuncios", "Probar un cuestionario", "Crear un cuestionario", "Recursos", "Legal", "Empresa", "Centro de ayuda", "Blogs", "Tutoriales", "Términos del servicio", "Política de privacidad", "Política de cookies", "Acerca de", "Contacto", "Primeros pasos", "Tutorial de inicio", "Repetir tutorial", "Perfil", "Apariencia", "Modo oscuro", "Voz", "Idioma", "Siguiente", "Atrás", "Omitir", "Finalizar", "Exámenes anteriores", "Pizarra"], "fr": ["Créer", "Étudier", "Explorer", "Accueil", "Tableau de bord", "Paramètres", "Se connecter", "Se déconnecter", "Gratuit, sans publicité", "Essayer un quiz", "Créer un quiz", "Ressources", "Légal", "Entreprise", "Centre d'aide", "Blogs", "Tutoriels", "Conditions d'utilisation", "Politique de confidentialité", "Politique de cookies", "À propos", "Contact", "Premiers pas", "Tutoriel de démarrage", "Revoir le tutoriel", "Profil", "Apparence", "Mode sombre", "Voix", "Langue", "Suivant", "Retour", "Passer", "Terminer", "Annales", "Tableau blanc"], "it": ["Crea", "Studia", "Esplora", "Home", "Pannello", "Impostazioni", "Accedi", "Esci", "Gratis, senza pubblicità", "Prova un quiz", "Crea un quiz", "Risorse", "Legale", "Azienda", "Centro assistenza", "Blog", "Tutorial", "Termini di servizio", "Informativa sulla privacy", "Informativa sui cookie", "Informazioni", "Contatti", "Primi passi", "Tutorial iniziale", "Ripeti il tutorial", "Profilo", "Aspetto", "Modalità scura", "Voce", "Lingua", "Avanti", "Indietro", "Salta", "Fine", "Prove passate", "Lavagna"], "de": ["Erstellen", "Lernen", "Entdecken", "Start", "Übersicht", "Einstellungen", "Anmelden", "Abmelden", "Kostenlos, keine Werbung", "Quiz ausprobieren", "Quiz erstellen", "Ressourcen", "Rechtliches", "Unternehmen", "Hilfe-Center", "Blogs", "Tutorials", "Nutzungsbedingungen", "Datenschutzerklärung", "Cookie-Richtlinie", "Über uns", "Kontakt", "Erste Schritte", "Einführungstutorial", "Tutorial erneut ansehen", "Profil", "Darstellung", "Dunkelmodus", "Stimme", "Sprache", "Weiter", "Zurück", "Überspringen", "Fertig", "Frühere Prüfungen", "Whiteboard"], "ga": ["Cruthaigh", "Staidéar", "Iniúch", "Baile", "Deais", "Socruithe", "Sínigh isteach", "Sínigh amach", "Saor in aisce, gan fógraí", "Bain triail as tráth na gceist", "Cruthaigh tráth na gceist", "Acmhainní", "Dlíthiúil", "Cuideachta", "Ionad cabhrach", "Blaganna", "Teagaisc", "Téarmaí seirbhíse", "Beartas príobháideachais", "Beartas fianán", "Fúinn", "Teagmháil", "Tús a chur", "Teagasc tosaithe", "Athsheinn an teagasc", "Próifíl", "Cuma", "Mód dorcha", "Guth", "Teanga", "Ar aghaidh", "Ar ais", "Scipeáil", "Críochnaigh", "Páipéir roimhe seo", "Clár bán"], "pt": ["Criar", "Estudar", "Explorar", "Início", "Painel", "Configurações", "Entrar", "Sair", "Grátis, sem anúncios", "Experimentar um quiz", "Criar um quiz", "Recursos", "Legal", "Empresa", "Central de ajuda", "Blogs", "Tutoriais", "Termos de serviço", "Política de privacidade", "Política de cookies", "Sobre", "Contato", "Primeiros passos", "Tutorial de introdução", "Repetir tutorial", "Perfil", "Aparência", "Modo escuro", "Voz", "Idioma", "Próximo", "Voltar", "Pular", "Concluir", "Provas anteriores", "Quadro branco"], "nl": ["Maak", "Studeren", "Ontdekken", "Start", "Dashboard", "Instellingen", "Inloggen", "Uitloggen", "Gratis, geen advertenties", "Probeer een quiz", "Maak een quiz", "Bronnen", "Juridisch", "Bedrijf", "Helpcentrum", "Blogs", "Tutorials", "Servicevoorwaarden", "Privacybeleid", "Cookiebeleid", "Over", "Contact", "Aan de slag", "Kennismakingstutorial", "Tutorial opnieuw bekijken", "Profiel", "Weergave", "Donkere modus", "Stem", "Taal", "Volgende", "Terug", "Overslaan", "Klaar", "Oude examens", "Whiteboard"], "pl": ["Utwórz", "Ucz się", "Odkrywaj", "Start", "Panel", "Ustawienia", "Zaloguj się", "Wyloguj się", "Za darmo, bez reklam", "Wypróbuj quiz", "Utwórz quiz", "Zasoby", "Prawne", "Firma", "Centrum pomocy", "Blogi", "Samouczki", "Warunki usługi", "Polityka prywatności", "Polityka plików cookie", "O nas", "Kontakt", "Pierwsze kroki", "Samouczek powitalny", "Odtwórz samouczek", "Profil", "Wygląd", "Tryb ciemny", "Głos", "Język", "Dalej", "Wstecz", "Pomiń", "Zakończ", "Arkusze z lat ubiegłych", "Tablica"], "ru": ["Создать", "Учиться", "Обзор", "Главная", "Панель", "Настройки", "Войти", "Выйти", "Бесплатно, без рекламы", "Попробовать тест", "Создать тест", "Ресурсы", "Правовая информация", "Компания", "Справочный центр", "Блоги", "Руководства", "Условия обслуживания", "Политика конфиденциальности", "Политика cookie", "О нас", "Контакты", "Начало работы", "Вводное руководство", "Повторить обучение", "Профиль", "Оформление", "Тёмная тема", "Голос", "Язык", "Далее", "Назад", "Пропустить", "Готово", "Прошлые экзамены", "Доска"], "uk": ["Створити", "Навчатися", "Огляд", "Головна", "Панель", "Налаштування", "Увійти", "Вийти", "Безкоштовно, без реклами", "Спробувати тест", "Створити тест", "Ресурси", "Правова інформація", "Компанія", "Довідковий центр", "Блоги", "Посібники", "Умови обслуговування", "Політика конфіденційності", "Політика cookie", "Про нас", "Контакти", "Початок роботи", "Вступний посібник", "Повторити посібник", "Профіль", "Вигляд", "Темна тема", "Голос", "Мова", "Далі", "Назад", "Пропустити", "Готово", "Минулі іспити", "Дошка"], "ar": ["إنشاء", "دراسة", "استكشاف", "الرئيسية", "لوحة التحكم", "الإعدادات", "تسجيل الدخول", "تسجيل الخروج", "مجاني، بلا إعلانات", "جرّب اختبارًا", "أنشئ اختبارًا", "الموارد", "قانوني", "الشركة", "مركز المساعدة", "المدونات", "الدروس", "شروط الخدمة", "سياسة الخصوصية", "سياسة ملفات تعريف الارتباط", "حول", "اتصل بنا", "البدء", "الدرس التعريفي", "إعادة الدرس", "الملف الشخصي", "المظهر", "الوضع الداكن", "الصوت", "اللغة", "التالي", "رجوع", "تخطي", "إنهاء", "أوراق سابقة", "السبورة"], "ur": ["بنائیں", "پڑھائی", "دریافت", "ہوم", "ڈیش بورڈ", "ترتیبات", "سائن ان", "لاگ آؤٹ", "مفت، بغیر اشتہارات", "کوئز آزمائیں", "کوئز بنائیں", "وسائل", "قانونی", "کمپنی", "مدد کا مرکز", "بلاگز", "ٹیوٹوریلز", "سروس کی شرائط", "رازداری کی پالیسی", "کوکیز کی پالیسی", "ہمارے بارے میں", "رابطہ", "آغاز", "ابتدائی ٹیوٹوریل", "ٹیوٹوریل دوبارہ دیکھیں", "پروفائل", "ظاہری شکل", "ڈارک موڈ", "آواز", "زبان", "اگلا", "واپس", "چھوڑیں", "مکمل", "سابقہ پرچے", "وائٹ بورڈ"], "ps": ["جوړ کړئ", "زده کړه", "پلټنه", "کور", "ډشبورډ", "تنظیمات", "ننوتل", "وتل", "وړیا، پرته له اعلاناتو", "یو کویز وآزمویئ", "یو کویز جوړ کړئ", "سرچینې", "قانوني", "شرکت", "د مرستې مرکز", "بلاګونه", "ښوونکي", "د خدمت شرایط", "د محرمیت تګلاره", "د کوکیز تګلاره", "زموږ په اړه", "اړیکه", "پیل", "د پیل ښوونه", "ښوونه بیا وګورئ", "پروفایل", "ښکار", "تیاره حالته", "غږ", "ژبه", "بل", "شاته", "پرېښودل", "پای", "پخواني پاڼې", "وایټ بورډ"], "fa": ["ایجاد", "مطالعه", "کاوش", "خانه", "داشبورد", "تنظیمات", "ورود", "خروج", "رایگان، بدون تبلیغات", "آزمایش یک کوییز", "ساخت کوییز", "منابع", "حقوقی", "شرکت", "مرکز راهنما", "وبلاگ‌ها", "آموزش‌ها", "شرایط خدمات", "سیاست حریم خصوصی", "سیاست کوکی‌ها", "درباره", "تماس", "شروع", "آموزش آغازین", "پخش دوباره آموزش", "نمایه", "ظاهر", "حالت تاریک", "صدا", "زبان", "بعدی", "بازگشت", "رد کردن", "پایان", "آزمون‌های پیشین", "تخته سفید"], "hi": ["बनाएँ", "अध्ययन", "खोजें", "होम", "डैशबोर्ड", "सेटिंग्स", "साइन इन", "लॉग आउट", "मुफ़्त, बिना विज्ञापन", "क्विज़ आज़माएँ", "क्विज़ बनाएँ", "संसाधन", "कानूनी", "कंपनी", "सहायता केंद्र", "ब्लॉग", "ट्यूटोरियल", "सेवा की शर्तें", "गोपनीयता नीति", "कुकी नीति", "हमारे बारे में", "संपर्क", "शुरुआत करें", "ऑनबोर्डिंग ट्यूटोरियल", "ट्यूटोरियल दोबारा देखें", "प्रोफ़ाइल", "दिखावट", "डार्क मोड", "आवाज़", "भाषा", "आगे", "पीछे", "छोड़ें", "समाप्त", "पिछले प्रश्नपत्र", "व्हाइटबोर्ड"], "bn": ["তৈরি করুন", "পড়াশোনা", "ঘুরে দেখুন", "হোম", "ড্যাশবোর্ড", "সেটিংস", "সাইন ইন", "লগ আউট", "ফ্রি, বিজ্ঞাপন ছাড়া", "একটি কুইজ চেষ্টা করুন", "কুইজ তৈরি করুন", "রিসোর্স", "আইনি", "কোম্পানি", "সহায়তা কেন্দ্র", "ব্লগ", "টিউটোরিয়াল", "পরিষেবার শর্তাবলি", "গোপনীয়তা নীতি", "কুকি নীতি", "আমাদের সম্পর্কে", "যোগাযোগ", "শুরু করুন", "প্রারম্ভিক টিউটোরিয়াল", "টিউটোরিয়াল আবার দেখুন", "প্রোফাইল", "চেহারা", "ডার্ক মোড", "কণ্ঠস্বর", "ভাষা", "পরবর্তী", "পেছনে", "এড়িয়ে যান", "শেষ", "পূর্ববর্তী প্রশ্নপত্র", "হোয়াইটবোর্ড"], "zh": ["创建", "学习", "探索", "首页", "仪表盘", "设置", "登录", "退出登录", "免费，无广告", "试一试测验", "创建测验", "资源", "法律", "公司", "帮助中心", "博客", "教程", "服务条款", "隐私政策", "Cookie 政策", "关于", "联系我们", "开始使用", "新手教程", "重看教程", "个人资料", "外观", "深色模式", "语音", "语言", "下一步", "上一步", "跳过", "完成", "历年试卷", "白板"], "ja": ["作成", "学習", "探索", "ホーム", "ダッシュボード", "設定", "サインイン", "ログアウト", "無料・広告なし", "クイズを試す", "クイズを作成", "リソース", "法的情報", "会社情報", "ヘルプセンター", "ブログ", "チュートリアル", "利用規約", "プライバシーポリシー", "Cookie ポリシー", "概要", "お問い合わせ", "はじめに", "初回チュートリアル", "チュートリアルを再表示", "プロフィール", "外観", "ダークモード", "音声", "言語", "次へ", "戻る", "スキップ", "完了", "過去問", "ホワイトボード"], "ko": ["만들기", "공부", "둘러보기", "홈", "대시보드", "설정", "로그인", "로그아웃", "무료, 광고 없음", "퀴즈 체험", "퀴즈 만들기", "리소스", "법적 고지", "회사", "고객 센터", "블로그", "튜토리얼", "서비스 약관", "개인정보 처리방침", "쿠키 정책", "소개", "문의", "시작하기", "첫 사용 안내", "튜토리얼 다시 보기", "프로필", "화면", "다크 모드", "음성", "언어", "다음", "이전", "건너뛰기", "완료", "기출문제", "화이트보드"], "id": ["Buat", "Belajar", "Jelajahi", "Beranda", "Dasbor", "Pengaturan", "Masuk", "Keluar", "Gratis, tanpa iklan", "Coba kuis", "Buat kuis", "Sumber daya", "Hukum", "Perusahaan", "Pusat Bantuan", "Blog", "Tutorial", "Ketentuan Layanan", "Kebijakan Privasi", "Kebijakan Cookie", "Tentang", "Kontak", "Memulai", "Tutorial pengenalan", "Putar ulang tutorial", "Profil", "Tampilan", "Mode gelap", "Suara", "Bahasa", "Berikutnya", "Kembali", "Lewati", "Selesai", "Soal ujian sebelumnya", "Papan tulis"], "ms": ["Cipta", "Belajar", "Teroka", "Utama", "Papan Pemuka", "Tetapan", "Log masuk", "Log keluar", "Percuma, tanpa iklan", "Cuba kuiz", "Cipta kuiz", "Sumber", "Undang-undang", "Syarikat", "Pusat Bantuan", "Blog", "Tutorial", "Terma Perkhidmatan", "Dasar Privasi", "Dasar Kuki", "Tentang", "Hubungi", "Mula", "Tutorial permulaan", "Main semula tutorial", "Profil", "Penampilan", "Mod gelap", "Suara", "Bahasa", "Seterusnya", "Kembali", "Langkau", "Selesai", "Kertas peperiksaan lepas", "Papan putih"], "tr": ["Oluştur", "Çalış", "Keşfet", "Ana sayfa", "Panel", "Ayarlar", "Giriş yap", "Çıkış yap", "Ücretsiz, reklamsız", "Bir quiz dene", "Quiz oluştur", "Kaynaklar", "Hukuki", "Şirket", "Yardım Merkezi", "Bloglar", "Eğitimler", "Hizmet Şartları", "Gizlilik Politikası", "Çerez Politikası", "Hakkında", "İletişim", "Başlarken", "Başlangıç eğitimi", "Eğitimi tekrar oynat", "Profil", "Görünüm", "Karanlık mod", "Ses", "Dil", "İleri", "Geri", "Atla", "Bitir", "Geçmiş sınavlar", "Beyaz tahta"], "vi": ["Tạo", "Học", "Khám phá", "Trang chủ", "Bảng điều khiển", "Cài đặt", "Đăng nhập", "Đăng xuất", "Miễn phí, không quảng cáo", "Thử một bài kiểm tra", "Tạo bài kiểm tra", "Tài nguyên", "Pháp lý", "Công ty", "Trung tâm trợ giúp", "Blog", "Hướng dẫn", "Điều khoản dịch vụ", "Chính sách quyền riêng tư", "Chính sách cookie", "Giới thiệu", "Liên hệ", "Bắt đầu", "Hướng dẫn ban đầu", "Xem lại hướng dẫn", "Hồ sơ", "Giao diện", "Chế độ tối", "Giọng nói", "Ngôn ngữ", "Tiếp", "Quay lại", "Bỏ qua", "Hoàn tất", "Đề thi cũ", "Bảng trắng"]};

  const STORE_KEY = 'qf3_lang';
  const ROOTS = ['nav', '.lp-footer', '#modal-tutorial', '.view',
    '.view-hd', '.lp-hero', '.lp-core', '.lp-how', '.lp-exams', '.lp-final',
    '.lp-section-head', '.lp-split-head', '.lp-demo-head'];
  const SKIP_TAGS = new Set(['SCRIPT','STYLE','TEXTAREA','OPTION','CODE','PRE','SELECT']);
  const maps = { en: {} };
  KEYS.forEach(k => { maps.en[k] = k; });
  Object.keys(DATA).forEach(code => {
    const map = {};
    KEYS.forEach((key, i) => { map[key] = DATA[code][i] || key; });
    maps[code] = map;
  });

  let current = 'en';
  let map = maps.en;

  function normalise(code){
    const value = String(code || '').toLowerCase().split('-')[0];
    return maps[value] ? value : 'en';
  }

  function inRoot(el){
    if(!el || !el.closest) return false;
    return el.closest(ROOTS.join(','));
  }

  function skipped(el){
    if(!el || !el.closest) return true;
    if(el.closest('[data-no-i18n]')) return true;
    if(el.closest('.lp-preview')) return true;
    const tag = el.tagName;
    if(SKIP_TAGS.has(tag)) return true;
    return false;
  }

  function translateText(node){
    const el = node.parentElement;
    if(!el || skipped(el) || !inRoot(el)) return;
    const raw = node.nodeValue || '';
    const trimmed = raw.trim();
    if(!trimmed) return;
    const known = Object.prototype.hasOwnProperty.call(maps.en, trimmed);
    if(node.__qfKey === undefined){
      if(!known) return;
      node.__qfKey = trimmed;
      node.__qfSrc = raw;
    } else if(known && trimmed !== node.__qfKey){
      // App code changed the source text (for example "Next" → "Finish").
      node.__qfKey = trimmed;
      node.__qfSrc = raw;
    } else if(node.__qfOut !== undefined && trimmed !== node.__qfOut.trim() && !known){
      // Code replaced the translated text with something outside our dictionary.
      return;
    }
    const key = node.__qfKey;
    const source = node.__qfSrc !== undefined ? node.__qfSrc : raw;
    const lead = (source.match(/^\s*/) || [''])[0];
    const trail = (source.match(/\s*$/) || [''])[0];
    const out = map[key] || key;
    const next = lead + out + trail;
    node.__qfOut = out;
    if(node.nodeValue !== next) node.nodeValue = next;
  }

  function translateAttrs(el){
    if(!el || !el.getAttribute || skipped(el) || !inRoot(el)) return;
    ['placeholder','title','aria-label'].forEach(attr => {
      const value = el.getAttribute(attr);
      if(value === null) return;
      if(!el.__qfAttrs) el.__qfAttrs = {};
      if(el.__qfAttrs[attr] === undefined){
        const trimmed = value.trim();
        if(!(trimmed in maps.en)) return;
        el.__qfAttrs[attr] = value;
      }
      const orig = el.__qfAttrs[attr];
      const key = orig.trim();
      const translated = map[key] || key;
      if(value !== translated) el.setAttribute(attr, translated);
    });
  }

  function walk(root){
    if(!root) return;
    if(root.nodeType === 3){ translateText(root); return; }
    if(root.nodeType !== 1 && root.nodeType !== 9) return;
    if(root.nodeType === 1){
      if(skipped(root) && !root.matches?.(ROOTS.join(','))) return;
      translateAttrs(root);
    }
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, {
      acceptNode(node){
        if(node.nodeType === 1 && node.matches && node.matches('[data-no-i18n], .lp-preview')) return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      }
    });
    let node = walker.nextNode();
    while(node){
      if(node.nodeType === 3) translateText(node);
      else translateAttrs(node);
      node = walker.nextNode();
    }
  }

  function translateAll(){
    document.querySelectorAll(ROOTS.join(',')).forEach(root => walk(root));
  }

  function fillLanguageSelects(){
    document.querySelectorAll('select.qf-lang-select').forEach(sel => {
      const currentVal = sel.value || current;
      sel.innerHTML = LANGS.map(l =>
        '<option value="' + l.code + '"' + (l.code === currentVal ? ' selected' : '') + '>' +
        l.native + ' — ' + l.english + '</option>'
      ).join('');
      sel.value = currentVal;
      sel.setAttribute('data-no-i18n','');
      try { sel.dispatchEvent(new Event('qf-options')); } catch {}
    });
  }

  function apply(code, persist){
    current = normalise(code);
    map = maps[current];
    const meta = LANGS.find(l => l.code === current) || LANGS[0];
    document.documentElement.lang = current;
    document.documentElement.dir = meta.rtl ? 'rtl' : 'ltr';
    document.documentElement.setAttribute('data-lang', current);
    if(persist){ try { localStorage.setItem(STORE_KEY, current); } catch {} }
    fillLanguageSelects();
    translateAll();
    document.querySelectorAll('select.qf-lang-select').forEach(sel => { if(sel.value !== current) sel.value = current; });
    try { window.dispatchEvent(new CustomEvent('qf-language-change', { detail: { language: current } })); } catch {}
  }

  window.qfLanguages = LANGS;
  window.qfCurrentLanguage = () => current;
  window.qfSetLanguage = (code) => apply(code, true);
  window.qfTranslateNow = () => translateAll();
  window.qfT = (text) => (map && map[text]) || text;

  let saved = 'en';
  try { saved = localStorage.getItem(STORE_KEY) || (navigator.language || 'en'); } catch { saved = 'en'; }
  const start = () => {
    current = normalise(saved);
    fillLanguageSelects();
    apply(current, false);
    const observer = new MutationObserver(muts => {
      for(const m of muts){
        if(m.type === 'childList'){
          m.addedNodes.forEach(node => {
            if(node.nodeType === 3) translateText(node);
            else if(node.nodeType === 1 && inRoot(node)) walk(node);
          });
        } else if(m.type === 'characterData'){
          const el = m.target.parentElement;
          if(el && inRoot(el) && !skipped(el)){
            translateText(m.target);
          }
        }
      }
    });
    if(document.body) observer.observe(document.body, { childList: true, subtree: true, characterData: true });
  };
  if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
