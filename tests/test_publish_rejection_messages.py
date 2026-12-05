"""A refusal on the two agent-reachable publish paths reads in both languages."""
import ast
import re
from pathlib import Path

APPLICATION = Path(__file__).resolve().parents[1] / 'packages/core/src/opendirector/application'
# canvas.publishMedia -> publish_media (+ _director_plan_duration); timeline.publishRender -> _publish_render.
RAISERS = {
    'creation_media_publication.py': ('_director_plan_duration', 'publish_media'),
    'creation_canvas.py': ('_publish_render',),
}
CHINESE = re.compile(r'[\u4e00-\u9fff]')
# An English sentence, not a stray identifier: words separated by single spaces.
ENGLISH_SENTENCE = re.compile(r'[A-Za-z]+(?: [A-Za-z]+)+')


def raised_messages(filename, function):
    """Every `ContractError(code, message, ...)` raised directly in one function."""
    tree = ast.parse((APPLICATION / filename).read_text(encoding='utf-8'))
    definitions = [node for node in ast.walk(tree)
                   if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function]
    calls = sorted((call for node in definitions for call in ast.walk(node)
                    if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                    and call.func.id == 'ContractError'), key=lambda call: call.lineno)
    return [(f'{filename}:{call.lineno} ({function})', call.args) for call in calls], bool(definitions)


def test_publish_rejections_are_written_in_both_languages():
    problems = []
    for filename, functions in RAISERS.items():
        for function in functions:
            raised, defined = raised_messages(filename, function)
            if not defined:
                problems.append(f'{filename}: function {function} was not found')
            if defined and not raised:
                problems.append(f'{filename}: {function} raises no ContractError')
            for where, arguments in raised:
                if len(arguments) < 2:
                    problems.append(f'{where}: ContractError has no message argument')
                    continue
                message = arguments[1]
                if not (isinstance(message, ast.Constant) and isinstance(message.value, str)):
                    problems.append(f'{where}: the message is not a string literal')
                    continue
                if not CHINESE.search(message.value):
                    problems.append(f'{where}: no Chinese: {message.value!r}')
                elif not ENGLISH_SENTENCE.search(message.value):
                    problems.append(f'{where}: no English sentence: {message.value!r}')
    assert not problems, '\n' + '\n'.join(problems)
