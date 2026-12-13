"""Project command handlers; transport and idempotency live outside this module."""
from ...kernel.commands import CommandDefinition, CommandResult, COMMANDS


def rename(transaction, command):
    revision = next(v['revision'] for v in command['expectedVersions']
                    if v['objectType'] == 'project' and v['id'] == command['projectId'])
    transaction.rename(command['payload']['name'], revision)
    return CommandResult()


def definitions():
    return [CommandDefinition('project.create', COMMANDS + 'ProjectCreateCommand', None),
            CommandDefinition('project.rename', COMMANDS + 'ProjectRenameCommand', rename,
                lambda command, _transaction: {('project', command['projectId'])})]
