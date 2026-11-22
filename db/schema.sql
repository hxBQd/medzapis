-- schema.sql: АИС «МедЗапись», SQLite. Сгенерировано gen_schema.py из model_er.json.
-- Типы: DATE/DATETIME – TEXT (ISO 8601), BOOLEAN – INTEGER (0/1).
-- Внешние ключи в SQLite проверяются только при PRAGMA foreign_keys = ON (на каждое соединение).
PRAGMA foreign_keys = ON;

-- Отделение: Справочник отделений поликлиники
CREATE TABLE departments (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

-- Диагноз: Классификатор диагнозов МКБ-10 (класс, блок, код)
CREATE TABLE diagnoses (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    level TEXT NOT NULL CHECK (level IN ('класс', 'блок', 'код')),
    parent_id INTEGER,
    -- R13: ON DELETE RESTRICT – справочные и учётные данные не удаляются, пока на них есть ссылки
    FOREIGN KEY (parent_id) REFERENCES diagnoses (id) ON DELETE RESTRICT
);

-- Право доступа: Разрешённая операция в подсистеме
CREATE TABLE permissions (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    subsystem TEXT NOT NULL CHECK (subsystem IN ('Запись на приём', 'Электронная медицинская карта', 'Учёт врачей и расписания', 'Отчётность и статистика', 'Администрирование'))
);

-- Роль: Роль пользователя: администратор системы, регистратор, врач, пациент
CREATE TABLE roles (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE CHECK (name IN ('администратор системы', 'регистратор', 'врач', 'пациент'))
);

-- Вид услуги: Справочник видов услуг (анализ, процедура, исследование)
CREATE TABLE service_types (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL CHECK (category IN ('анализ', 'процедура', 'исследование')),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

-- Специальность: Справочник специальностей врачей
CREATE TABLE specialties (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

-- Право роли: Связь роли с разрешённой операцией
CREATE TABLE role_permissions (
    id INTEGER PRIMARY KEY,
    role_id INTEGER NOT NULL,
    permission_id INTEGER NOT NULL,
    UNIQUE (role_id, permission_id),
    -- R21: ON DELETE CASCADE – связующая таблица: пара права теряет смысл без роли
    FOREIGN KEY (role_id) REFERENCES roles (id) ON DELETE CASCADE,
    -- R22: ON DELETE CASCADE – связующая таблица: пара права теряет смысл без права
    FOREIGN KEY (permission_id) REFERENCES permissions (id) ON DELETE CASCADE
);

-- Кабинет: Справочник кабинетов
CREATE TABLE rooms (
    id INTEGER PRIMARY KEY,
    room_number TEXT NOT NULL UNIQUE,
    department_id INTEGER NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    -- R3: ON DELETE RESTRICT – справочные и учётные данные не удаляются, пока на них есть ссылки
    FOREIGN KEY (department_id) REFERENCES departments (id) ON DELETE RESTRICT
);

-- Пользователь: Учётная запись пользователя системы
CREATE TABLE users (
    id INTEGER PRIMARY KEY,
    login TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    password_salt TEXT NOT NULL,
    full_name TEXT,
    role_id INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('активна', 'заблокирована')),
    failed_attempts INTEGER NOT NULL DEFAULT 0 CHECK (failed_attempts >= 0),
    -- R18: ON DELETE RESTRICT – справочные и учётные данные не удаляются, пока на них есть ссылки
    FOREIGN KEY (role_id) REFERENCES roles (id) ON DELETE RESTRICT
);

-- Врач: Запись о враче в справочнике
CREATE TABLE doctors (
    id INTEGER PRIMARY KEY,
    last_name TEXT NOT NULL,
    first_name TEXT NOT NULL,
    middle_name TEXT,
    specialty_id INTEGER NOT NULL,
    department_id INTEGER NOT NULL,
    room_id INTEGER,
    is_chief INTEGER NOT NULL CHECK (is_chief IN (0, 1)),
    user_id INTEGER UNIQUE,
    -- R1: ON DELETE RESTRICT – справочные и учётные данные не удаляются, пока на них есть ссылки
    FOREIGN KEY (specialty_id) REFERENCES specialties (id) ON DELETE RESTRICT,
    -- R2: ON DELETE RESTRICT – справочные и учётные данные не удаляются, пока на них есть ссылки
    FOREIGN KEY (department_id) REFERENCES departments (id) ON DELETE RESTRICT,
    -- R4: ON DELETE RESTRICT – справочные и учётные данные не удаляются, пока на них есть ссылки
    FOREIGN KEY (room_id) REFERENCES rooms (id) ON DELETE RESTRICT,
    -- R20: ON DELETE SET NULL – удаление учётной записи не удаляет карточку врача
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE SET NULL
);

-- Журнал операций: Журнал операций, событий и ошибок
CREATE TABLE operation_logs (
    id INTEGER PRIMARY KEY,
    user_id INTEGER,
    logged_at TEXT NOT NULL,
    event_kind TEXT NOT NULL CHECK (event_kind IN ('операция', 'событие', 'ошибка')),
    operation_type TEXT NOT NULL,
    object_name TEXT,
    object_id INTEGER,
    description TEXT NOT NULL,
    -- R23: ON DELETE RESTRICT – справочные и учётные данные не удаляются, пока на них есть ссылки
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE RESTRICT
);

-- Пациент: Пациент поликлиники и его регистрационные данные
CREATE TABLE patients (
    id INTEGER PRIMARY KEY,
    card_number TEXT NOT NULL UNIQUE,
    last_name TEXT NOT NULL,
    first_name TEXT NOT NULL,
    middle_name TEXT,
    birth_date TEXT NOT NULL,
    phone TEXT,
    email TEXT,
    policy_number TEXT UNIQUE,
    user_id INTEGER UNIQUE,
    registered_at TEXT NOT NULL,
    -- R19: ON DELETE SET NULL – удаление учётной записи не удаляет карточку пациента
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE SET NULL
);

-- Расписание приёма: Интервал приёма врача (запись расписания)
CREATE TABLE schedule_slots (
    id INTEGER PRIMARY KEY,
    doctor_id INTEGER NOT NULL,
    room_id INTEGER NOT NULL,
    start_at TEXT NOT NULL,
    end_at TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('свободен', 'занят', 'недоступен')),
    UNIQUE (doctor_id, start_at),
    CHECK (end_at > start_at),
    -- R5: ON DELETE RESTRICT – справочные и учётные данные не удаляются, пока на них есть ссылки
    FOREIGN KEY (doctor_id) REFERENCES doctors (id) ON DELETE RESTRICT,
    -- R6: ON DELETE RESTRICT – справочные и учётные данные не удаляются, пока на них есть ссылки
    FOREIGN KEY (room_id) REFERENCES rooms (id) ON DELETE RESTRICT
);

-- Запись на приём: Запись пациента на интервал приёма
CREATE TABLE appointments (
    id INTEGER PRIMARY KEY,
    patient_id INTEGER NOT NULL,
    slot_id INTEGER NOT NULL,
    created_by_user_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('активна', 'перенесена', 'отменена', 'явился', 'неявка', 'состоялась')),
    change_reason TEXT,
    attendance_marked_at TEXT,
    -- R8: ON DELETE RESTRICT – справочные и учётные данные не удаляются, пока на них есть ссылки
    FOREIGN KEY (patient_id) REFERENCES patients (id) ON DELETE RESTRICT,
    -- R7: ON DELETE RESTRICT – справочные и учётные данные не удаляются, пока на них есть ссылки
    FOREIGN KEY (slot_id) REFERENCES schedule_slots (id) ON DELETE RESTRICT,
    -- R9: ON DELETE RESTRICT – справочные и учётные данные не удаляются, пока на них есть ссылки
    FOREIGN KEY (created_by_user_id) REFERENCES users (id) ON DELETE RESTRICT
);

-- Медицинская карта (запись приёма): Версия записи медицинской карты по итогам приёма
CREATE TABLE medical_records (
    id INTEGER PRIMARY KEY,
    appointment_id INTEGER NOT NULL,
    version_no INTEGER NOT NULL,
    complaints TEXT,
    diagnosis_id INTEGER,
    recommendations TEXT,
    author_user_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (appointment_id, version_no),
    -- R10: ON DELETE RESTRICT – справочные и учётные данные не удаляются, пока на них есть ссылки
    FOREIGN KEY (appointment_id) REFERENCES appointments (id) ON DELETE RESTRICT,
    -- R12: ON DELETE RESTRICT – справочные и учётные данные не удаляются, пока на них есть ссылки
    FOREIGN KEY (diagnosis_id) REFERENCES diagnoses (id) ON DELETE RESTRICT,
    -- R11: ON DELETE RESTRICT – справочные и учётные данные не удаляются, пока на них есть ссылки
    FOREIGN KEY (author_user_id) REFERENCES users (id) ON DELETE RESTRICT
);

-- Уведомление: Напоминание о приёме в очереди отправки
CREATE TABLE notifications (
    id INTEGER PRIMARY KEY,
    appointment_id INTEGER NOT NULL,
    contact TEXT NOT NULL,
    message_text TEXT NOT NULL,
    scheduled_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('ожидает', 'доставлено', 'ошибка')),
    status_at TEXT,
    -- R17: ON DELETE RESTRICT – справочные и учётные данные не удаляются, пока на них есть ссылки
    FOREIGN KEY (appointment_id) REFERENCES appointments (id) ON DELETE RESTRICT
);

-- Назначение: Назначение анализа, процедуры или исследования
CREATE TABLE prescriptions (
    id INTEGER PRIMARY KEY,
    appointment_id INTEGER NOT NULL,
    service_type_id INTEGER NOT NULL,
    prescribed_at TEXT NOT NULL,
    comment TEXT,
    status TEXT NOT NULL CHECK (status IN ('назначено', 'выполнено', 'отменено')),
    -- R14: ON DELETE RESTRICT – справочные и учётные данные не удаляются, пока на них есть ссылки
    FOREIGN KEY (appointment_id) REFERENCES appointments (id) ON DELETE RESTRICT,
    -- R15: ON DELETE RESTRICT – справочные и учётные данные не удаляются, пока на них есть ссылки
    FOREIGN KEY (service_type_id) REFERENCES service_types (id) ON DELETE RESTRICT
);

-- Результат обследования: Результат обследования по назначению
CREATE TABLE examination_results (
    id INTEGER PRIMARY KEY,
    prescription_id INTEGER NOT NULL,
    result_date TEXT NOT NULL,
    result_text TEXT NOT NULL,
    -- R16: ON DELETE RESTRICT – справочные и учётные данные не удаляются, пока на них есть ссылки
    FOREIGN KEY (prescription_id) REFERENCES prescriptions (id) ON DELETE RESTRICT
);

-- C1: двойная запись на один интервал недопустима (отменённые и перенесённые интервал не занимают)
CREATE UNIQUE INDEX ux_appointments_busy_slot ON appointments (slot_id)
    WHERE status IN ('активна', 'явился', 'неявка', 'состоялась');

-- C11: один кабинет - один приём в одно время. Интервалы разных врачей (и одного врача) в одном кабинете не пересекаются по времени;
-- интервалы «недоступен» (отпуск, перерыв) кабинет не занимают. Индекс ускоряет проверку триггеров.
CREATE INDEX ix_schedule_slots_room_time ON schedule_slots (room_id, start_at);

CREATE TRIGGER trg_schedule_slots_room_insert
BEFORE INSERT ON schedule_slots
WHEN NEW.state <> 'недоступен' AND EXISTS (
    SELECT 1 FROM schedule_slots o
    WHERE o.room_id = NEW.room_id AND o.state <> 'недоступен'
      AND o.start_at < NEW.end_at AND o.end_at > NEW.start_at
)
BEGIN
    SELECT RAISE(ABORT, 'schedule_slots: кабинет в это время занят другим интервалом');
END;

CREATE TRIGGER trg_schedule_slots_room_update
BEFORE UPDATE OF doctor_id, room_id, start_at, end_at, state ON schedule_slots
WHEN NEW.state <> 'недоступен' AND EXISTS (
    SELECT 1 FROM schedule_slots o
    WHERE o.id <> NEW.id AND o.room_id = NEW.room_id AND o.state <> 'недоступен'
      AND o.start_at < NEW.end_at AND o.end_at > NEW.start_at
)
BEGIN
    SELECT RAISE(ABORT, 'schedule_slots: кабинет в это время занят другим интервалом');
END;

-- C10: журнал операций не изменяется и не удаляется
CREATE TRIGGER trg_operation_logs_no_update
BEFORE UPDATE ON operation_logs
BEGIN
    SELECT RAISE(ABORT, 'operation_logs: UPDATE запрещён (журнал неизменяем)');
END;

CREATE TRIGGER trg_operation_logs_no_delete
BEFORE DELETE ON operation_logs
BEGIN
    SELECT RAISE(ABORT, 'operation_logs: DELETE запрещён (журнал неизменяем)');
END;

-- C6, C7: физическое удаление записей карты, назначений и результатов запрещено
CREATE TRIGGER trg_medical_records_no_delete
BEFORE DELETE ON medical_records
BEGIN
    SELECT RAISE(ABORT, 'medical_records: DELETE запрещён (исправление через новую версию или статус)');
END;

CREATE TRIGGER trg_prescriptions_no_delete
BEFORE DELETE ON prescriptions
BEGIN
    SELECT RAISE(ABORT, 'prescriptions: DELETE запрещён (исправление через новую версию или статус)');
END;

CREATE TRIGGER trg_examination_results_no_delete
BEFORE DELETE ON examination_results
BEGIN
    SELECT RAISE(ABORT, 'examination_results: DELETE запрещён (исправление через новую версию или статус)');
END;
