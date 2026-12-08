from aiogram.fsm.state import State, StatesGroup


class RegistrationStates(StatesGroup):
    consent = State()
    full_name = State()
    group_code = State()
    room = State()
    gender = State()
    confirm = State()


class EditProfileStates(StatesGroup):
    full_name = State()
    group_code = State()
    room = State()
    gender = State()


class PrintOrderStates(StatesGroup):
    choose_mode = State()
    upload_file = State()
    configure_draft = State()
    input_copies = State()
    awaiting_payment = State()
    awaiting_receipt = State()
    replace_with_pdf = State()


class ClientProblemStates(StatesGroup):
    describe_problem = State()


class AdminOrderStates(StatesGroup):
    input_large_file_pages = State()
    message_client = State()
