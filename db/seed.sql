-- seed_ref.sql: справочные данные и учётные записи АИС «МедЗапись».
-- Опорная дата (единый «сегодня» для всех дат событий этого файла).
--   * Обычный запуск: текущий день СУБД, date('now', 'localtime') - тот же локальный день, что и datetime.now() приложения.
--   * Тесты и демо: db.init_db(path, today='ГГГГ-ММ-ДД') заранее создаёт seed_ctx с заданной датой;
--     тогда IF NOT EXISTS ниже ничего не меняет, и вся генерация идёт от этой даты.
-- Даты событий (расписание, записи, медкарты, назначения, результаты, уведомления, журнал, registered_at)
-- записаны как смещение в днях от seed_ctx.today + время суток; даты рождения пациентов не сдвигаются.
-- Смещения посчитаны от «сегодня» исходной сборки (2026-11-09): отрицательные - прошлое, положительные - будущее.
CREATE TEMP TABLE IF NOT EXISTS seed_ctx AS
    SELECT date('now', 'localtime') AS today;

-- Сгенерировано seed_ref.py. Пароли здесь только в виде хеша с солью (werkzeug, pbkdf2:sha256).
PRAGMA foreign_keys = ON;
BEGIN;

INSERT INTO roles (id, name) VALUES
    (1, 'администратор системы'),
    (2, 'регистратор'),
    (3, 'врач'),
    (4, 'пациент');

INSERT INTO permissions (id, code, name, subsystem) VALUES
    (1, 'appt.search', 'Поиск свободного времени приёма', 'Запись на приём'),
    (2, 'appt.create', 'Оформление записи на приём', 'Запись на приём'),
    (3, 'appt.reschedule', 'Перенос записи на приём', 'Запись на приём'),
    (4, 'appt.cancel', 'Отмена записи на приём', 'Запись на приём'),
    (5, 'appt.mark_attendance', 'Отметка явки пациента', 'Запись на приём'),
    (6, 'card.view', 'Просмотр медицинской карты', 'Электронная медицинская карта'),
    (7, 'card.edit', 'Ведение записей медицинской карты', 'Электронная медицинская карта'),
    (8, 'rx.create', 'Назначение анализов, процедур и исследований', 'Электронная медицинская карта'),
    (9, 'result.add', 'Внесение результатов обследования', 'Электронная медицинская карта'),
    (10, 'doctor.manage', 'Ведение справочника врачей', 'Учёт врачей и расписания'),
    (11, 'schedule.manage', 'Ведение расписания приёма', 'Учёт врачей и расписания'),
    (12, 'refs.manage', 'Ведение справочников', 'Учёт врачей и расписания'),
    (13, 'report.view', 'Просмотр отчётов и статистики', 'Отчётность и статистика'),
    (14, 'report.export', 'Выгрузка отчётов', 'Отчётность и статистика'),
    (15, 'user.manage', 'Управление учётными записями', 'Администрирование'),
    (16, 'role.manage', 'Управление ролями и правами', 'Администрирование'),
    (17, 'log.view', 'Просмотр журнала операций', 'Администрирование');

INSERT INTO role_permissions (id, role_id, permission_id) VALUES
    (1, 1, 10),
    (2, 1, 12),
    (3, 1, 13),
    (4, 1, 14),
    (5, 1, 15),
    (6, 1, 16),
    (7, 1, 17),
    (8, 2, 1),
    (9, 2, 2),
    (10, 2, 3),
    (11, 2, 4),
    (12, 2, 5),
    (13, 2, 11),
    (14, 2, 13),
    (15, 3, 1),
    (16, 3, 5),
    (17, 3, 6),
    (18, 3, 7),
    (19, 3, 8),
    (20, 3, 9),
    (21, 3, 13),
    (22, 4, 1),
    (23, 4, 2),
    (24, 4, 3),
    (25, 4, 4),
    (26, 4, 6);

-- 1.2: 16 специальностей по отделениям. Связь «отделение - специальность» в схеме явная таблицей не задана: она определяется
-- парой (doctors.department_id, doctors.specialty_id). Допустимые пары:
--   Неврологическое (3):            Невролог (4); Врач физической и реабилитационной медицины (6); Физиотерапевт (7)
--   Терапевтическое (1):            Терапевт (1); Кардиолог (3); Гастроэнтеролог (8); Пульмонолог (9); Эндокринолог (10)
--   Хирургическое (2):              Хирург (2); Травматолог-ортопед (5); Уролог (11); Сердечно-сосудистый хирург (12)
--   Психиатрическое (4):            Психиатр (13); Врач-психотерапевт (14)
--   Кожно-венерологическое (5):     Дерматовенеролог (15); Врач-косметолог (16)
-- Идентификаторы 1-4 сохранены; 5 (прежний «Офтальмолог», вне перечня 1.2) занят травматологом-ортопедом - на него ссылается врач 6.
INSERT INTO specialties (id, name) VALUES
    (1, 'Терапевт'),
    (2, 'Хирург'),
    (3, 'Кардиолог'),
    (4, 'Невролог'),
    (5, 'Травматолог-ортопед'),
    (6, 'Врач физической и реабилитационной медицины'),
    (7, 'Физиотерапевт'),
    (8, 'Гастроэнтеролог'),
    (9, 'Пульмонолог'),
    (10, 'Эндокринолог'),
    (11, 'Уролог'),
    (12, 'Сердечно-сосудистый хирург'),
    (13, 'Психиатр'),
    (14, 'Врач-психотерапевт'),
    (15, 'Дерматовенеролог'),
    (16, 'Врач-косметолог');

-- 1.2: пять отделений. Идентификаторы 1-3 сохранены (на них ссылаются кабинеты и врачи): 3 - бывшее консультативное, теперь неврологическое.
INSERT INTO departments (id, name) VALUES
    (1, 'Терапевтическое отделение'),
    (2, 'Хирургическое отделение'),
    (3, 'Неврологическое отделение'),
    (4, 'Психиатрическое отделение'),
    (5, 'Кожно-венерологическое отделение');

-- 1.4: кабинеты. 20 кабинетов = 20 врачей (по одному «основному» кабинету на врача, у каждого отделения кабинетов ровно столько,
-- сколько врачей). Идентификаторы и номера 1-8 прежние (на них ссылаются врачи 1-6, интервалы и тексты уведомлений);
-- 301 (id 7, кардиология на 3 этаже) остаётся в терапевтическом отделении (1.2). Новые кабинеты - id 9-20.
-- Нумерация: 1xx - терапевтическое, 2xx - хирургическое, 30x - неврологическое, 41x - психиатрическое, 42x - кожно-венерологическое.
-- Номер 401 не занят (его создаёт тест справочников).
-- Правило «второго кабинета» (врач принимает в двух кабинетах, схема не менялась: `doctors.room_id` - основной кабинет,
-- `schedule_slots.room_id` - кабинет конкретного интервала): интервалы с началом ДО 13:00 - в основном кабинете врача,
-- интервалы с началом с 13:00 (после обеда) - в СЛЕДУЮЩЕМ по номеру кабинете того же отделения (по кругу, после последнего - первый).
-- Так каждый кабинет утром занимает один врач (его основной), а после обеда - другой (врач предыдущего кабинета),
-- пересечений нет по построению, кабинеты заняты весь рабочий день и каждый день одинаково. Интервалы врачей 1-6 приведены к правилу
-- (после обеда - второй кабинет); интервалы врачей 7-20 и расписание на месяц строятся по этому правилу в 1.5.
INSERT INTO rooms (id, room_number, department_id) VALUES
    (1, '101', 1),
    (2, '102', 1),
    (3, '103', 1),
    (4, '201', 2),
    (5, '202', 2),
    (6, '203', 2),
    (7, '301', 1),
    (8, '302', 3),
    (9, '104', 1),
    (10, '105', 1),
    (11, '106', 1),
    (12, '107', 1),
    (13, '204', 2),
    (14, '205', 2),
    (15, '303', 3),
    (16, '304', 3),
    (17, '410', 4),
    (18, '411', 4),
    (19, '420', 5),
    (20, '421', 5);

INSERT INTO service_types (id, name, category) VALUES
    (1, 'Общий анализ крови', 'анализ'),
    (2, 'Биохимический анализ крови', 'анализ'),
    (3, 'Общий анализ мочи', 'анализ'),
    (4, 'Анализ крови на глюкозу', 'анализ'),
    (5, 'Внутримышечная инъекция', 'процедура'),
    (6, 'Перевязка', 'процедура'),
    (7, 'Физиотерапевтическая процедура', 'процедура'),
    (8, 'Ингаляция', 'процедура'),
    (9, 'Электрокардиография', 'исследование'),
    (10, 'УЗИ брюшной полости', 'исследование'),
    (11, 'Рентген грудной клетки', 'исследование'),
    (12, 'МРТ головного мозга', 'исследование');

INSERT INTO diagnoses (id, code, name, level, parent_id) VALUES
    (1, 'IX', 'Болезни системы кровообращения', 'класс', NULL),
    (2, 'I10-I15', 'Болезни, характеризующиеся повышенным кровяным давлением', 'блок', 1),
    (3, 'I10', 'Эссенциальная (первичная) гипертензия', 'код', 2),
    (4, 'I11', 'Гипертензивная болезнь сердца', 'код', 2),
    (5, 'I20-I25', 'Ишемическая болезнь сердца', 'блок', 1),
    (6, 'I20', 'Стенокардия', 'код', 5),
    (7, 'I25', 'Хроническая ишемическая болезнь сердца', 'код', 5),
    (8, 'X', 'Болезни органов дыхания', 'класс', NULL),
    (9, 'J00-J06', 'Острые респираторные инфекции верхних дыхательных путей', 'блок', 8),
    (10, 'J00', 'Острый назофарингит', 'код', 9),
    (11, 'J02', 'Острый фарингит', 'код', 9),
    (12, 'J06', 'Острые инфекции верхних дыхательных путей множественной локализации', 'код', 9),
    (13, 'J40-J47', 'Хронические болезни нижних дыхательных путей', 'блок', 8),
    (14, 'J44', 'Хроническая обструктивная лёгочная болезнь', 'код', 13),
    (15, 'J45', 'Астма', 'код', 13),
    (16, 'XI', 'Болезни органов пищеварения', 'класс', NULL),
    (17, 'K20-K31', 'Болезни пищевода, желудка и двенадцатиперстной кишки', 'блок', 16),
    (18, 'K25', 'Язва желудка', 'код', 17),
    (19, 'K29', 'Гастрит и дуоденит', 'код', 17),
    (20, 'K80-K87', 'Болезни желчного пузыря и поджелудочной железы', 'блок', 16),
    (21, 'K80', 'Желчнокаменная болезнь', 'код', 20),
    (22, 'K81', 'Холецистит', 'код', 20),
    (23, 'IV', 'Болезни эндокринной системы, расстройства питания и нарушения обмена веществ', 'класс', NULL),
    (24, 'E10-E14', 'Сахарный диабет', 'блок', 23),
    (25, 'E10', 'Инсулинозависимый сахарный диабет', 'код', 24),
    (26, 'E11', 'Инсулиннезависимый сахарный диабет', 'код', 24),
    (27, 'E65-E68', 'Ожирение и другие виды избыточности питания', 'блок', 23),
    (28, 'E66', 'Ожирение', 'код', 27),
    (29, 'XIII', 'Болезни костно-мышечной системы и соединительной ткани', 'класс', NULL),
    (30, 'M15-M19', 'Артрозы', 'блок', 29),
    (31, 'M17', 'Гонартроз', 'код', 30),
    (32, 'M40-M54', 'Дорсопатии', 'блок', 29),
    (33, 'M42', 'Остеохондроз позвоночника', 'код', 32),
    (34, 'M54', 'Дорсалгия', 'код', 32),
    (35, 'VI', 'Болезни нервной системы', 'класс', NULL),
    (36, 'G40-G47', 'Эпизодические и пароксизмальные расстройства', 'блок', 35),
    (37, 'G43', 'Мигрень', 'код', 36),
    (38, 'G47', 'Нарушения сна', 'код', 36),
    (39, 'G50-G59', 'Поражения отдельных нервов, нервных корешков и сплетений', 'блок', 35),
    (40, 'G56', 'Мононевропатии верхней конечности', 'код', 39),
    (41, 'G54', 'Поражения нервных корешков и сплетений', 'код', 39);

INSERT INTO users (id, login, password_hash, password_salt, full_name, role_id, status, failed_attempts) VALUES
    (1, 'admin', 'pbkdf2:sha256:1000000$qmOICPkGtgqSgxE2$077aae5b33fd0454c9830c48cbdeab11f51ebf0a975bf44e798db613fd0c0e2b', 'qmOICPkGtgqSgxE2', 'Соколов Виктор Андреевич', 1, 'активна', 0),
    (2, 'registrar', 'pbkdf2:sha256:1000000$p7qDoxFQDTWhiR35$bb470998d777fb1337c393c070da615c2b0354a23d3f37f7a6facfbda3394808', 'p7qDoxFQDTWhiR35', 'Новикова Татьяна Юрьевна', 2, 'активна', 0),
    (3, 'dr_ivanova', 'pbkdf2:sha256:1000000$6nr1LiezqUmazTHG$5604178717e4ac00bd793d5c120153250fda1349288832dcd623065548a8c583', '6nr1LiezqUmazTHG', NULL, 3, 'активна', 0),
    (4, 'dr_petrov', 'pbkdf2:sha256:1000000$9dPwqhJDtr46UIpc$8ac6a46afc6a936d89cd3329e64363d069be7c42f670797d4aecbc8d09124191', '9dPwqhJDtr46UIpc', NULL, 3, 'активна', 0),
    (5, 'dr_smirnov', 'pbkdf2:sha256:1000000$zayL7Bz4EzPtavNI$52752498da7a17d203b72d9849519d4ba001410d75ac455de664e38a05c35873', 'zayL7Bz4EzPtavNI', NULL, 3, 'активна', 0),
    (6, 'dr_kozlova', 'pbkdf2:sha256:1000000$QSn8jEcHy4HdoTnB$79b5a27eb9ee2bc9066108933cd72410998e99639684271047e411b704d6a0f6', 'QSn8jEcHy4HdoTnB', NULL, 3, 'активна', 0),
    (7, 'dr_orlov', 'pbkdf2:sha256:1000000$msLqkzRye5xfPN7C$a2d1289038072b8f4549f5e371704da0a64f60f0360c91be408253b676c7007e', 'msLqkzRye5xfPN7C', NULL, 3, 'активна', 0),
    (8, 'dr_lebedeva', 'pbkdf2:sha256:1000000$gCDth0K1z7J24TII$dc9dc2480da064204e473fbbc73fe1988779b2b343e10b6201b4b40299c07f7c', 'gCDth0K1z7J24TII', NULL, 3, 'активна', 0),
    (9, 'patient_sidorov', 'pbkdf2:sha256:1000000$ko8K0T79W7VJCuHu$8eed72b9a46d870c88df126da108e959b398dc7b646309f6d29674a41d41f430', 'ko8K0T79W7VJCuHu', NULL, 4, 'активна', 0),
    (10, 'patient_kuznetsova', 'pbkdf2:sha256:1000000$hv5wV9snk52eddFL$d00666e54739e4c36e8c04eb7d6f73c60666de20528c579025fb2638b82b361b', 'hv5wV9snk52eddFL', NULL, 4, 'активна', 0),
    (11, 'patient_morozov', 'pbkdf2:sha256:1000000$KgmqdCyW7OwXWzv9$71bd70a780c9c5b574690e5ec1309d1656029c0d4905ac8a66262c28a6a150c8', 'KgmqdCyW7OwXWzv9', NULL, 4, 'активна', 0),
    -- 1.3 (доп.): учётные записи врачей 7-20 (роль «врач»), id 12-25 следом за пациентами; пароли - в seed_accounts.md
    (12, 'dr_krylova', 'pbkdf2:sha256:1000000$t3XFflLWji8FH0k4$e9d9c2b8be6d910564d9d9f3b2ea757765fc91b02dd13d1f89815264f7d1b8a7', 't3XFflLWji8FH0k4', NULL, 3, 'активна', 0),
    (13, 'dr_alekseeva', 'pbkdf2:sha256:1000000$I5cSq2hWP1KSCjpQ$fed150e08c6b1268cec2cbbee6d5a76dd53615567c7df82fe539cf2db8750619', 'I5cSq2hWP1KSCjpQ', NULL, 3, 'активна', 0),
    (14, 'dr_nikitin', 'pbkdf2:sha256:1000000$lpr8mnj5L0Igcfog$6e4cba12682edf11e6238a138852aa18aa259d71ab6f3f5451d584e4f8d63de3', 'lpr8mnj5L0Igcfog', NULL, 3, 'активна', 0),
    (15, 'dr_solovyova', 'pbkdf2:sha256:1000000$Gc2sti9MxOnNnavy$198b59f312c98510525c6772a3dbdd5326861575b0b631cd0bd1c38df525afe9', 'Gc2sti9MxOnNnavy', NULL, 3, 'активна', 0),
    (16, 'dr_tikhonova', 'pbkdf2:sha256:1000000$yzw4SKbOqHZyYxFW$9fbcde559b3c7b846e54d4e93aa050dacaf15261d5f66671ef59ead35dee96cf', 'yzw4SKbOqHZyYxFW', NULL, 3, 'активна', 0),
    (17, 'dr_gromov', 'pbkdf2:sha256:1000000$2C6n5hmwo140ke1V$42b5d3ccbe1c26d4c86a9bd88afdbc4d46ffaf0bc61e723f812fb075a5935360', '2C6n5hmwo140ke1V', NULL, 3, 'активна', 0),
    (18, 'dr_kravtsov', 'pbkdf2:sha256:1000000$L90I7zzG3QiqgCK3$2ed4641260e0124c0922130263244397ee7c59a390b9d853cba20b53c276085b', 'L90I7zzG3QiqgCK3', NULL, 3, 'активна', 0),
    (19, 'dr_belyaev', 'pbkdf2:sha256:1000000$c5WKf4TwFDWMbKkw$08b91aab5fd6b8a93bfd46e99cfd1072ca71ca2a35ae364fd2da1a4ce89c7810', 'c5WKf4TwFDWMbKkw', NULL, 3, 'активна', 0),
    (20, 'dr_kovaleva', 'pbkdf2:sha256:1000000$zfcLODBGyVL3lcVZ$5d0d005327e26400f5a429945cbc7084d6b063e8157d55e6ba1ae7ab734e9ac1', 'zfcLODBGyVL3lcVZ', NULL, 3, 'активна', 0),
    (21, 'dr_yakovlev', 'pbkdf2:sha256:1000000$Wgqh0RK0KanXlaOo$d0e2f5a27f4afb747a2ef566444813d508b35b912dd9734b7566ba415275cf70', 'Wgqh0RK0KanXlaOo', NULL, 3, 'активна', 0),
    (22, 'dr_zaitsev', 'pbkdf2:sha256:1000000$cgY9pMPhJmAvS23C$b750d1c0e4fee2898f52ba0f8607c5ac04ceb75b9949eff8d8460237c035a1b9', 'cgY9pMPhJmAvS23C', NULL, 3, 'активна', 0),
    (23, 'dr_melnikova', 'pbkdf2:sha256:1000000$gljvwgE8IezlDLfi$5ce594ef1bb4ce274354b2164c973fb7c1768b797227da63c54818db49db9468', 'gljvwgE8IezlDLfi', NULL, 3, 'активна', 0),
    (24, 'dr_frolova', 'pbkdf2:sha256:1000000$yIw1I0F27z2MUsLA$6488d09e5e50a1d608be31a67d4121fae4b30d1121b72a74fcc12619cb99da43', 'yIw1I0F27z2MUsLA', NULL, 3, 'активна', 0),
    (25, 'dr_lapteva', 'pbkdf2:sha256:1000000$lkmYw0LchnNBY9tK$26ad882d068a11d9caee34fda4168c6c4bec6c862063a2b8350fbb9b13b01679', 'lkmYw0LchnNBY9tK', NULL, 3, 'активна', 0),
    -- 1.6: учётные записи пациентов 4-10 (роль «пациент»), id 26-32 следом за врачами; у каждого пациента своя запись, пароли - в seed_accounts.md
    (26, 'patient_popova', 'pbkdf2:sha256:1000000$39rr5wDz1TZ1f9p1$1afdcf6bf610178a7460cc9e2c9127b080344351810fd48b2b4e2a8a30df4486', '39rr5wDz1TZ1f9p1', NULL, 4, 'активна', 0),
    (27, 'patient_vasilyev', 'pbkdf2:sha256:1000000$C0y4O8CBr95y200R$417f5eb909cab0a776cd3629c64be11261948241101015c2b01244477a5e7b13', 'C0y4O8CBr95y200R', NULL, 4, 'активна', 0),
    (28, 'patient_fedorova', 'pbkdf2:sha256:1000000$R5vE3O70HYadVmXx$cca8b75b1edd30e7452279e48919b3ace98bca768915fa5fdda181f1047a09c1', 'R5vE3O70HYadVmXx', NULL, 4, 'активна', 0),
    (29, 'patient_grigoryev', 'pbkdf2:sha256:1000000$VZssAiAmfCSc1K3h$9d46d332c95c73354fc334961a7c7895af578154e1b9089028c133bb56888468', 'VZssAiAmfCSc1K3h', NULL, 4, 'активна', 0),
    (30, 'patient_zakharova', 'pbkdf2:sha256:1000000$GVXs8cMFCwHHa290$b5230cfedb92be754117188bd426bc38d0ede93e5dd29273c0cb41e513440292', 'GVXs8cMFCwHHa290', NULL, 4, 'активна', 0),
    (31, 'patient_nikolaev', 'pbkdf2:sha256:1000000$BdIfl4l9h0GQ3ij5$d44f0d4f5b635951fa265c8c3aff63270f9c6547cb72cd4844c18f38a9a4c14c', 'BdIfl4l9h0GQ3ij5', NULL, 4, 'активна', 0),
    (32, 'patient_belova', 'pbkdf2:sha256:1000000$4WSGM5WKpJa4lala$f7b5bc14f21cdeb9702ad6f0057b036eafa11a9afcf8623108f8aa7ff28ada3e', '4WSGM5WKpJa4lala', NULL, 4, 'активна', 0);

-- 1.2: врач 4 (кардиолог) - в терапевтическом отделении, врач 6 - травматолог-ортопед (специальность «Офтальмолог» выведена из справочника); полный состав врачей - 1.3 (ниже, id 7-20).
INSERT INTO doctors (id, last_name, first_name, middle_name, specialty_id, department_id, room_id, is_chief, user_id) VALUES
    (1, 'Иванова', 'Анна', 'Сергеевна', 1, 1, 1, 1, 3),
    (2, 'Петров', 'Игорь', 'Николаевич', 1, 1, 2, 0, 4),
    (3, 'Смирнов', 'Олег', 'Викторович', 2, 2, 4, 0, 5),
    (4, 'Козлова', 'Мария', 'Андреевна', 3, 1, 7, 0, 6),
    (5, 'Орлов', 'Дмитрий', 'Павлович', 4, 3, 8, 0, 7),
    (6, 'Лебедева', 'Елена', 'Игоревна', 5, 2, 5, 0, 8);

-- 1.3: врачи 7-20 (всего 20 = 12/5/3 по группам нагрузки 60/25/15%): покрыты все 16 специальностей.
-- С учётными записями dr_* (users 12-25, роль «врач»; в начале блока users). 1.4: основные кабинеты закреплены (room_id), все в своём
-- отделении, у каждого врача свой основной кабинет; второй кабинет - по правилу из комментария к rooms. Слотов и приёмов у них пока нет (1.5).
INSERT INTO doctors (id, last_name, first_name, middle_name, specialty_id, department_id, room_id, is_chief, user_id) VALUES
    (7, 'Крылова', 'Галина', 'Петровна', 1, 1, 3, 0, 12),
    (8, 'Алексеева', 'Татьяна', 'Романовна', 3, 1, 9, 0, 13),
    (9, 'Никитин', 'Андрей', 'Сергеевич', 8, 1, 10, 0, 14),
    (10, 'Соловьёва', 'Ирина', 'Павловна', 9, 1, 11, 0, 15),
    (11, 'Тихонова', 'Валентина', 'Олеговна', 10, 1, 12, 0, 16),
    (12, 'Громов', 'Виктор', 'Алексеевич', 2, 2, 6, 0, 17),
    (13, 'Кравцов', 'Денис', 'Игоревич', 11, 2, 13, 0, 18),
    (14, 'Беляев', 'Станислав', 'Михайлович', 12, 2, 14, 0, 19),
    (15, 'Ковалёва', 'Наталья', 'Борисовна', 6, 3, 15, 0, 20),
    (16, 'Яковлев', 'Павел', 'Георгиевич', 7, 3, 16, 0, 21),
    (17, 'Зайцев', 'Игорь', 'Леонидович', 13, 4, 17, 0, 22),
    (18, 'Мельникова', 'Оксана', 'Васильевна', 14, 4, 18, 0, 23),
    (19, 'Фролова', 'Екатерина', 'Дмитриевна', 15, 5, 19, 0, 24),
    (20, 'Лаптева', 'Дарья', 'Сергеевна', 16, 5, 20, 0, 25);

INSERT INTO patients (id, card_number, last_name, first_name, middle_name, birth_date, phone, email, policy_number, user_id, registered_at) VALUES
    (1, '000101', 'Сидоров', 'Алексей', 'Иванович', '1985-03-14', '+7 900 111-22-33', 'sidorov@example.com', '1234567890123456', 9, datetime((SELECT today FROM seed_ctx) || ' 09:00:00', '-69 days')),
    (2, '000102', 'Кузнецова', 'Ольга', 'Петровна', '1992-11-02', '+7 900 222-33-44', 'kuznetsova@example.com', '2345678901234567', 10, datetime((SELECT today FROM seed_ctx) || ' 09:00:00', '-69 days')),
    (3, '000103', 'Морозов', 'Никита', 'Александрович', '2001-07-25', '+7 900 333-44-55', 'morozov@example.com', '3456789012345678', 11, datetime((SELECT today FROM seed_ctx) || ' 09:00:00', '-69 days'));

COMMIT;

-- seed_data.sql: расписание, пациенты, записи, карты, назначения, уведомления, журнал.
-- Сгенерировано seed_data.py; старт расписания - опорная дата seed_ctx.today (история с today - 5 дней).
PRAGMA foreign_keys = ON;
BEGIN;

INSERT INTO patients (id, card_number, last_name, first_name, middle_name, birth_date, phone, email, policy_number, user_id, registered_at) VALUES
    (4, '000104', 'Попова', 'Наталья', 'Викторовна', '1978-05-21', '+7 900 444-55-66', 'popova@example.com', '4567890123456789', 26, datetime((SELECT today FROM seed_ctx) || ' 10:00:00', '-60 days')),
    (5, '000105', 'Васильев', 'Сергей', 'Дмитриевич', '1969-12-09', '+7 900 555-66-77', NULL, '5678901234567890', 27, datetime((SELECT today FROM seed_ctx) || ' 10:00:00', '-60 days')),
    (6, '000106', 'Фёдорова', 'Ирина', 'Олеговна', '1995-02-17', '+7 900 666-77-88', 'fedorova@example.com', '6789012345678901', 28, datetime((SELECT today FROM seed_ctx) || ' 10:00:00', '-60 days')),
    (7, '000107', 'Григорьев', 'Павел', 'Андреевич', '1988-08-30', '+7 900 777-88-99', NULL, '7890123456789012', 29, datetime((SELECT today FROM seed_ctx) || ' 10:00:00', '-60 days')),
    (8, '000108', 'Захарова', 'Людмила', 'Ивановна', '1954-01-12', '+7 900 888-99-00', NULL, '8901234567890123', 30, datetime((SELECT today FROM seed_ctx) || ' 10:00:00', '-60 days')),
    (9, '000109', 'Николаев', 'Артём', 'Игоревич', '2005-10-04', '+7 900 999-00-11', 'nikolaev@example.com', NULL, 31, datetime((SELECT today FROM seed_ctx) || ' 10:00:00', '-60 days')),
    (10, '000110', 'Белова', 'Екатерина', 'Сергеевна', '1983-06-18', '+7 901 000-11-22', NULL, '0123456789012345', 32, datetime((SELECT today FROM seed_ctx) || ' 10:00:00', '-60 days'));

-- 1.5: расписание приёма на весь горизонт записи (от текущего дня до месяца вперёд) для всех 20 врачей.
--   * Единая граница горизонта: последний разрешённый день = опорная дата + 1 календарный месяц (если в следующем месяце такого числа нет -
--     последний день этого месяца: 31.01 -> 28.02). Сегодняшний день входит в горизонт, следующий за последним днём - уже нет.
--     Приложение считает ту же границу в blueprints/booking.py (horizon_last); совпадение закреплено тестом.
--   * Рабочие дни - понедельник-пятница. Если опорная дата выпала на выходной, первым рабочим днём (индекс 0) становится ближайший
--     понедельник: в выходные приёма нет, поэтому записи «на сегодня» из набора переезжают на первый рабочий день.
--   * Время приёма: 09:00-16:40 (начало интервала), шаг 20 минут, обеденный перерыв 13:00-14:00 без интервалов (12 утренних + 9 дневных).
--   * Кабинет интервала - по правилу второго кабинета (см. комментарий к rooms): начало до 13:00 - основной кабинет врача (doctors.room_id),
--     с 13:00 - следующий по номеру кабинет того же отделения по кругу (у последнего - первый). Интервал не пересекает 13:00.
--   * Интервалы создаются свободными; «занят» ставится ниже по записям, «недоступен» - по отсутствию врача. Свободные интервалы
--     остаются исходными данными для поиска и записи (отдельного механизма слотов нет), записи 1.8-1.9 переводят их в «занят».
--   * Идентификаторы: прежние интервалы врачей 1-6 (3 рабочих дня до первого рабочего дня и 10 после него, 1638 штук) сохраняют номера 1-1638
--     (на них ссылаются записи, тесты и документация); остальные получают следующие номера по порядку (день, врач, время).
--   * У врачей 7-20 прошедших интервалов нет (истории приёмов у них нет).
CREATE TEMP TABLE seed_wd (idx INTEGER PRIMARY KEY, day TEXT NOT NULL);
INSERT INTO seed_wd (idx, day)
WITH RECURSIVE
ctx(d0, hz) AS (
    SELECT date(today, CASE strftime('%w', today) WHEN '6' THEN '+2 days' WHEN '0' THEN '+1 days' ELSE '+0 days' END),
           min(date(date(today, 'start of month', '+1 month'), '+' || (CAST(strftime('%d', today) AS INTEGER) - 1) || ' days'),
               date(today, 'start of month', '+2 months', '-1 day'))
    FROM seed_ctx
),
cal(day) AS (
    SELECT date(d0, '-10 days') FROM ctx
    UNION ALL
    SELECT date(day, '+1 days') FROM cal, ctx WHERE day < ctx.hz
),
wd(day, rn) AS (
    SELECT day, ROW_NUMBER() OVER (ORDER BY day) FROM cal WHERE strftime('%w', day) NOT IN ('0', '6')
)
SELECT wd.rn - (SELECT rn FROM wd, ctx WHERE wd.day = ctx.d0), wd.day FROM wd
WHERE wd.rn - (SELECT rn FROM wd, ctx WHERE wd.day = ctx.d0) >= -3;

INSERT INTO schedule_slots (id, doctor_id, room_id, start_at, end_at, state)
WITH RECURSIVE
k(n) AS (SELECT 0 UNION ALL SELECT n + 1 FROM k WHERE n < 20),
t(st) AS (SELECT CASE WHEN n < 12 THEN 540 + 20 * n ELSE 840 + 20 * (n - 12) END FROM k),
rr(id, second_id) AS (
    SELECT id, COALESCE(LEAD(id) OVER w, FIRST_VALUE(id) OVER w) FROM rooms
    WINDOW w AS (PARTITION BY department_id ORDER BY room_number ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)
)
SELECT ROW_NUMBER() OVER (ORDER BY CASE WHEN d.id <= 6 AND wd.idx <= 9 THEN 0 ELSE 1 END, wd.day, d.id, t.st),
       d.id,
       CASE WHEN t.st < 780 THEN d.room_id ELSE rr.second_id END,
       wd.day || ' ' || printf('%02d:%02d:00', t.st / 60, t.st % 60),
       wd.day || ' ' || printf('%02d:%02d:00', (t.st + 20) / 60, (t.st + 20) % 60),
       'свободен'
FROM seed_wd wd
JOIN doctors d ON d.room_id IS NOT NULL AND (wd.idx >= 0 OR d.id <= 6)
JOIN rr ON rr.id = d.room_id
JOIN t;

INSERT INTO appointments (id, patient_id, slot_id, created_by_user_id, created_at, status, change_reason, attendance_marked_at) VALUES
    (1, 1, 1, 9, datetime(date((SELECT start_at FROM schedule_slots WHERE id = 1), '-5 days') || ' 11:00:00'), 'состоялась', NULL, datetime((SELECT start_at FROM schedule_slots WHERE id = 1), '+0 minutes')),
    (2, 4, 2, 2, datetime(date((SELECT start_at FROM schedule_slots WHERE id = 2), '-5 days') || ' 11:00:00'), 'состоялась', NULL, datetime((SELECT start_at FROM schedule_slots WHERE id = 2), '+0 minutes')),
    (3, 2, 193, 10, datetime(date((SELECT start_at FROM schedule_slots WHERE id = 193), '-5 days') || ' 11:00:00'), 'состоялась', NULL, datetime((SELECT start_at FROM schedule_slots WHERE id = 193), '+0 minutes')),
    (4, 5, 150, 2, datetime(date((SELECT start_at FROM schedule_slots WHERE id = 150), '-5 days') || ' 11:00:00'), 'состоялась', NULL, datetime((SELECT start_at FROM schedule_slots WHERE id = 150), '+0 minutes')),
    (5, 3, 175, 11, datetime(date((SELECT start_at FROM schedule_slots WHERE id = 175), '-5 days') || ' 11:00:00'), 'состоялась', NULL, datetime((SELECT start_at FROM schedule_slots WHERE id = 175), '+0 minutes')),
    (6, 6, 358, 2, datetime(date((SELECT start_at FROM schedule_slots WHERE id = 358), '-5 days') || ' 11:00:00'), 'состоялась', NULL, datetime((SELECT start_at FROM schedule_slots WHERE id = 358), '+0 minutes')),
    (7, 7, 256, 2, datetime(date((SELECT start_at FROM schedule_slots WHERE id = 256), '-5 days') || ' 11:00:00'), 'неявка', NULL, datetime((SELECT start_at FROM schedule_slots WHERE id = 256), '+20 minutes')),
    (8, 8, 34, 2, datetime(date((SELECT start_at FROM schedule_slots WHERE id = 34), '-5 days') || ' 11:00:00'), 'неявка', NULL, datetime((SELECT start_at FROM schedule_slots WHERE id = 34), '+20 minutes')),
    (9, 9, 344, 2, datetime(date((SELECT start_at FROM schedule_slots WHERE id = 344), '-5 days') || ' 11:00:00'), 'явился', NULL, datetime((SELECT start_at FROM schedule_slots WHERE id = 344), '-5 minutes')),
    (10, 1, 379, 9, datetime((SELECT today FROM seed_ctx) || ' 12:00:00', '-1 days'), 'активна', NULL, NULL),
    (11, 2, 446, 10, datetime((SELECT today FROM seed_ctx) || ' 12:00:00', '-1 days'), 'активна', NULL, NULL),
    (12, 10, 526, 2, datetime((SELECT today FROM seed_ctx) || ' 12:00:00', '-1 days'), 'активна', NULL, NULL),
    (13, 3, 604, 11, datetime((SELECT today FROM seed_ctx) || ' 12:00:00', '-1 days'), 'активна', NULL, NULL),
    (14, 4, 427, 2, datetime((SELECT today FROM seed_ctx) || ' 12:00:00', '-1 days'), 'отменена', 'отмена по просьбе пациента', NULL),
    (15, 5, 427, 2, datetime((SELECT today FROM seed_ctx) || ' 12:00:00', '-1 days'), 'активна', NULL, NULL),
    (16, 6, 610, 2, datetime((SELECT today FROM seed_ctx) || ' 12:00:00', '-4 days'), 'перенесена', 'перенос на другой день по просьбе пациента', NULL),
    (17, 6, 865, 2, datetime((SELECT today FROM seed_ctx) || ' 12:00:00', '-1 days'), 'активна', NULL, NULL),
    (18, 7, 643, 2, datetime((SELECT today FROM seed_ctx) || ' 12:00:00', '-4 days'), 'отменена', 'пациент заболел', NULL),
    (19, 8, 779, 2, datetime((SELECT today FROM seed_ctx) || ' 12:00:00', '-1 days'), 'активна', NULL, NULL);

-- 1.5: состояние интервалов по записям и отсутствию врачей. «Занят» - интервал с записью в статусе активна, явился, неявка или состоялась
-- (отменённые и перенесённые интервал освободили - он остаётся «свободен»); те же статусы занимают интервал в индексе C1. Остальные
-- интервалы свободны и доступны для поиска и записи. Врач 5 отсутствует (отпуск) на 3 рабочих дня со второго по четвёртый от первого
-- рабочего дня - как в прежнем наборе (интервалы этих дней «недоступен», кабинет они не занимают).
UPDATE schedule_slots SET state = 'занят'
WHERE id IN (SELECT slot_id FROM appointments WHERE status IN ('активна', 'явился', 'неявка', 'состоялась'));
UPDATE schedule_slots SET state = 'недоступен'
WHERE doctor_id = 5 AND state = 'свободен' AND substr(start_at, 1, 10) IN (SELECT day FROM seed_wd WHERE idx BETWEEN 2 AND 4);

INSERT INTO medical_records (id, appointment_id, version_no, complaints, diagnosis_id, recommendations, author_user_id, created_at) VALUES
    (1, 1, 1, 'Боль в горле, температура 37,5', 10, 'Обильное питьё, постельный режим', 3, datetime((SELECT start_at FROM schedule_slots WHERE id = 1), '+20 minutes')),
    (2, 1, 2, 'Боль в горле, температура 37,5, кашель', 12, 'Постельный режим, полоскание горла, повторный осмотр через 5 дней', 3, datetime((SELECT start_at FROM schedule_slots WHERE id = 1), '+1460 minutes')),
    (3, 2, 1, 'Головная боль, повышенное давление', 3, 'Контроль давления, ЭКГ', 3, datetime((SELECT start_at FROM schedule_slots WHERE id = 2), '+20 minutes')),
    (4, 3, 1, 'Боль за грудиной при нагрузке', 6, 'ЭКГ, ограничить нагрузки', 6, datetime((SELECT start_at FROM schedule_slots WHERE id = 193), '+20 minutes')),
    (5, 4, 1, 'Боль в эпигастрии после еды', 19, 'Диета, УЗИ брюшной полости', 4, datetime((SELECT start_at FROM schedule_slots WHERE id = 150), '+20 minutes')),
    (6, 4, 2, 'Боль в эпигастрии после еды, изжога', 18, 'Диета, наблюдение у гастроэнтеролога', 4, datetime((SELECT start_at FROM schedule_slots WHERE id = 150), '+2900 minutes')),
    (7, 5, 1, 'Боль в пояснице', 34, 'Покой, физиотерапия', 5, datetime((SELECT start_at FROM schedule_slots WHERE id = 175), '+20 minutes')),
    (8, 6, 1, 'Ухудшение зрения вблизи', NULL, 'Подбор очков', 8, datetime((SELECT start_at FROM schedule_slots WHERE id = 358), '+20 minutes')),
    (9, 9, 1, 'Периодические головные боли', NULL, NULL, 7, datetime((SELECT start_at FROM schedule_slots WHERE id = 344), '+20 minutes'));

INSERT INTO prescriptions (id, appointment_id, service_type_id, prescribed_at, comment, status) VALUES
    (1, 2, 9, datetime((SELECT start_at FROM schedule_slots WHERE id = 2), '+15 minutes'), 'Электрокардиография', 'выполнено'),
    (2, 3, 2, datetime((SELECT start_at FROM schedule_slots WHERE id = 193), '+15 minutes'), 'Биохимия крови', 'выполнено'),
    (3, 3, 9, datetime((SELECT start_at FROM schedule_slots WHERE id = 193), '+15 minutes'), NULL, 'назначено'),
    (4, 4, 10, datetime((SELECT start_at FROM schedule_slots WHERE id = 150), '+15 minutes'), 'Натощак', 'назначено'),
    (5, 5, 6, datetime((SELECT start_at FROM schedule_slots WHERE id = 175), '+15 minutes'), NULL, 'выполнено'),
    (6, 1, 1, datetime((SELECT start_at FROM schedule_slots WHERE id = 1), '+15 minutes'), 'Отменено врачом при повторном осмотре', 'отменено');

INSERT INTO examination_results (id, prescription_id, result_date, result_text) VALUES
    (1, 1, date((SELECT prescribed_at FROM prescriptions WHERE id = 1), '+1 days'), 'Ритм синусовый, ЧСС 72 уд/мин, без патологических изменений'),
    (2, 2, date((SELECT prescribed_at FROM prescriptions WHERE id = 2), '+1 days'), 'Холестерин 5,8 ммоль/л, глюкоза 5,1 ммоль/л'),
    (3, 5, date((SELECT prescribed_at FROM prescriptions WHERE id = 5), '+1 days'), 'Перевязка выполнена, швы в порядке');

INSERT INTO notifications (id, appointment_id, contact, message_text, scheduled_at, status, status_at) VALUES
    (1, 1, '+7 900 111-22-33', 'Напоминание: приём ' || strftime('%d.%m.%Y', (SELECT start_at FROM schedule_slots WHERE id = 1)) || ' в ' || strftime('%H:%M', (SELECT start_at FROM schedule_slots WHERE id = 1)) || ', Иванова А.С., кабинет ' || (SELECT r.room_number FROM schedule_slots s JOIN rooms r ON r.id = s.room_id WHERE s.id = 1) || '.', datetime(date((SELECT start_at FROM schedule_slots WHERE id = 1), '-1 days') || ' 10:00:00'), 'доставлено', datetime(date((SELECT start_at FROM schedule_slots WHERE id = 1), '-1 days') || ' 10:01:00')),
    (2, 2, '+7 900 444-55-66', 'Напоминание: приём ' || strftime('%d.%m.%Y', (SELECT start_at FROM schedule_slots WHERE id = 2)) || ' в ' || strftime('%H:%M', (SELECT start_at FROM schedule_slots WHERE id = 2)) || ', Иванова А.С., кабинет ' || (SELECT r.room_number FROM schedule_slots s JOIN rooms r ON r.id = s.room_id WHERE s.id = 2) || '.', datetime(date((SELECT start_at FROM schedule_slots WHERE id = 2), '-1 days') || ' 10:00:00'), 'доставлено', datetime(date((SELECT start_at FROM schedule_slots WHERE id = 2), '-1 days') || ' 10:01:00')),
    (3, 7, '+7 900 777-88-99', 'Напоминание: приём ' || strftime('%d.%m.%Y', (SELECT start_at FROM schedule_slots WHERE id = 256)) || ' в ' || strftime('%H:%M', (SELECT start_at FROM schedule_slots WHERE id = 256)) || ', Иванова А.С., кабинет ' || (SELECT r.room_number FROM schedule_slots s JOIN rooms r ON r.id = s.room_id WHERE s.id = 256) || '.', datetime(date((SELECT start_at FROM schedule_slots WHERE id = 256), '-1 days') || ' 10:00:00'), 'ошибка', datetime(date((SELECT start_at FROM schedule_slots WHERE id = 256), '-1 days') || ' 10:01:00')),
    (4, 10, '+7 900 111-22-33', 'Напоминание: приём ' || strftime('%d.%m.%Y', (SELECT start_at FROM schedule_slots WHERE id = 379)) || ' в ' || strftime('%H:%M', (SELECT start_at FROM schedule_slots WHERE id = 379)) || ', Иванова А.С., кабинет ' || (SELECT r.room_number FROM schedule_slots s JOIN rooms r ON r.id = s.room_id WHERE s.id = 379) || '.', datetime(date((SELECT start_at FROM schedule_slots WHERE id = 379), '-1 days') || ' 10:00:00'), 'доставлено', datetime(date((SELECT start_at FROM schedule_slots WHERE id = 379), '-1 days') || ' 10:01:00')),
    (5, 11, '+7 900 222-33-44', 'Напоминание: приём ' || strftime('%d.%m.%Y', (SELECT start_at FROM schedule_slots WHERE id = 446)) || ' в ' || strftime('%H:%M', (SELECT start_at FROM schedule_slots WHERE id = 446)) || ', Козлова М.А., кабинет ' || (SELECT r.room_number FROM schedule_slots s JOIN rooms r ON r.id = s.room_id WHERE s.id = 446) || '.', datetime(date((SELECT start_at FROM schedule_slots WHERE id = 446), '-1 days') || ' 10:00:00'), 'доставлено', datetime(date((SELECT start_at FROM schedule_slots WHERE id = 446), '-1 days') || ' 10:01:00')),
    (6, 12, '+7 901 000-11-22', 'Напоминание: приём ' || strftime('%d.%m.%Y', (SELECT start_at FROM schedule_slots WHERE id = 526)) || ' в ' || strftime('%H:%M', (SELECT start_at FROM schedule_slots WHERE id = 526)) || ', Петров И.Н., кабинет ' || (SELECT r.room_number FROM schedule_slots s JOIN rooms r ON r.id = s.room_id WHERE s.id = 526) || '.', datetime(date((SELECT start_at FROM schedule_slots WHERE id = 526), '-1 days') || ' 10:00:00'), 'ожидает', NULL),
    (7, 17, '+7 900 666-77-88', 'Напоминание: приём ' || strftime('%d.%m.%Y', (SELECT start_at FROM schedule_slots WHERE id = 865)) || ' в ' || strftime('%H:%M', (SELECT start_at FROM schedule_slots WHERE id = 865)) || ', Лебедева Е.И., кабинет ' || (SELECT r.room_number FROM schedule_slots s JOIN rooms r ON r.id = s.room_id WHERE s.id = 865) || '.', datetime(date((SELECT start_at FROM schedule_slots WHERE id = 865), '-1 days') || ' 10:00:00'), 'ожидает', NULL),
    (8, 19, '+7 900 888-99-00', 'Напоминание: приём ' || strftime('%d.%m.%Y', (SELECT start_at FROM schedule_slots WHERE id = 779)) || ' в ' || strftime('%H:%M', (SELECT start_at FROM schedule_slots WHERE id = 779)) || ', Петров И.Н., кабинет ' || (SELECT r.room_number FROM schedule_slots s JOIN rooms r ON r.id = s.room_id WHERE s.id = 779) || '.', datetime(date((SELECT start_at FROM schedule_slots WHERE id = 779), '-1 days') || ' 10:00:00'), 'ожидает', NULL);

INSERT INTO operation_logs (id, user_id, logged_at, event_kind, operation_type, object_name, object_id, description) VALUES
    (1, 3, (SELECT created_at FROM medical_records WHERE id = 1), 'операция', 'создание', 'medical_records', 1, 'Создана запись медицинской карты'),
    (2, 3, (SELECT created_at FROM medical_records WHERE id = 2), 'операция', 'исправление', 'medical_records', 2, 'Исправление записи: создана версия 2'),
    (3, NULL, (SELECT scheduled_at FROM notifications WHERE id = 3), 'ошибка', 'отправка', 'notifications', 3, 'Шлюз уведомлений недоступен, напоминание оставлено в очереди'),
    (4, 2, datetime((SELECT today FROM seed_ctx) || ' 09:30:00', '-3 days'), 'операция', 'перенос', 'appointments', 16, 'Перенос записи на другой интервал'),
    (5, 3, datetime((SELECT today FROM seed_ctx) || ' 08:50:00', '-2 days'), 'ошибка', 'вход', 'users', 3, 'Неверный пароль, неудачных попыток: 1'),
    (6, 1, datetime((SELECT today FROM seed_ctx) || ' 08:00:00', '-1 days'), 'событие', 'расписание', 'schedule_slots', NULL, 'Сформировано расписание приёма на 14 дней'),
    (7, 9, datetime((SELECT today FROM seed_ctx) || ' 11:55:00', '-1 days'), 'операция', 'вход', 'users', 9, 'Вход пациента в систему'),
    (8, 2, datetime((SELECT today FROM seed_ctx) || ' 12:00:00', '-1 days'), 'операция', 'создание', 'appointments', 10, 'Оформлена запись на приём'),
    (9, 2, datetime((SELECT today FROM seed_ctx) || ' 12:30:00', '-1 days'), 'операция', 'отмена', 'appointments', 14, 'Отмена записи, интервал освобождён');

COMMIT;

DROP TABLE IF EXISTS temp.seed_wd;
DROP TABLE IF EXISTS temp.seed_ctx;
