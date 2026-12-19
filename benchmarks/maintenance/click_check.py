"""Behavior of aliases under registration, help, chaining and invocation."""
import click
from click.testing import CliRunner
import pytest


def command():
    @click.command('internal', short_help='Ship packages')
    @click.argument('package')
    @click.pass_context
    def cmd(ctx, package):
        click.echo(f'{ctx.parent.invoked_subcommand}:{ctx.info_name}:{package}')
    return cmd


def test_1_local():
    root, sibling = click.Group('a'), click.Group('b')
    cmd = command()
    for g in (root, sibling):
        g.add_command(cmd, name='deploy')
    root.add_alias('push', 'deploy')
    ctx = click.Context(root)
    assert root.get_command(ctx, 'push') is cmd
    assert root.list_commands(ctx) == list(root.commands) == ['deploy']
    assert sibling.get_command(click.Context(sibling), 'push') is None
    result = CliRunner().invoke(root, ['push', 'app'])
    assert result.exit_code == 0 and result.stdout.endswith(':app\n')


def test_1_names():
    g = click.Group('g', commands={'deploy': command()})
    g.add_alias('push', 'deploy')
    for name in ['', '--push', '-q', 'cli release', 'push', 'deploy', 'two\twords']:
        with pytest.raises(ValueError):
            g.add_alias(name, 'deploy')
    for other in ['push', 'missing']:
        with pytest.raises(ValueError):
            g.add_alias('alias', other)
    with pytest.raises(ValueError):
        g.add_command(command(), name='push')


def test_2_batch():
    g = click.Group('g')
    g.add_command(command(), name='deploy', aliases=iter(['push', 'ship']))
    for bad, error in [('single', TypeError), (['a', 'a'], ValueError),
                       (['b', 'test'], ValueError), (['a', 'push'], ValueError)]:
        with pytest.raises(error):
            g.add_command(command(), name='test', aliases=bad)
        for name in ('a', 'b', 'test'):
            assert g.get_command(click.Context(g), name) is None
    assert g.get_command(click.Context(g), 'ship') is g.commands['deploy']


def test_2_decorators():
    g = click.Group('g')

    @g.group('g2', aliases=['child'])
    def sub():
        pass

    @sub.command('deploy', aliases=['ship'])
    def child():
        click.echo('ok')

    r = CliRunner().invoke(g, ['child', 'ship'])
    assert r.exit_code == 0 and r.output.strip() == 'ok'


def test_3_display():
    g = click.Group('g')
    g.add_command(command(), 'deploy', aliases=['ship', 'push'])
    g.add_command(click.Command('private', hidden=True), aliases=['secret'])
    out = CliRunner().invoke(g, ['--help']).output
    assert out.count('push') == 1 and 'deploy (aliases: push, ship)' in out
    assert 'private' not in out and 'secret' not in out
    ctx = click.Context(g)
    assert [(c.value, c.help) for c in g.shell_complete(ctx, 's')] == [('ship', 'Ship packages')]
    data = g.to_info_dict(ctx)
    assert set(data['commands']) == {'deploy', 'private'}
    assert data['aliases']['push'] == data['aliases']['ship'] == 'deploy'


def test_4_deprecated():
    g = click.Group('g', context_settings={'token_normalize_func': str.lower})
    g.add_command(command(), 'deploy')
    g.add_alias('legacy', 'deploy', deprecated='Switch by July')
    runner = CliRunner()
    r = runner.invoke(g, ['LEGACY', 'pkg'])
    assert r.exit_code == 0 and r.stderr.lower().count('deprecated') == 1
    assert all(x in r.stderr.lower() for x in ('legacy', 'deploy', 'switch by july'))
    assert 'legacy' not in runner.invoke(g, ['--help']).output
    assert not runner.invoke(g, ['deploy', 'pkg']).stderr
    assert not g.shell_complete(click.Context(g), 'leg')
    assert g.to_info_dict(click.Context(g))['aliases']['legacy'] == 'deploy'


def test_4_chain(capsys):
    g = click.Group('g', chain=True)
    g.add_command(command(), 'deploy')
    g.add_alias('old', 'deploy', deprecated=True)
    ctx = click.Context(g, resilient_parsing=True)
    g.get_command(ctx, 'old')
    g.resolve_command(ctx, ['old', 'pkg'])
    assert capsys.readouterr().err == ''
    r = CliRunner().invoke(g, ['old', 'one', 'deploy', 'two'])
    assert r.exit_code == 0 and r.stderr.lower().count('deprecated') == 1
    assert 'one' in r.stdout and 'two' in r.stdout


def test_5_names():
    g = click.Group('g')
    g.add_command(command(), 'deploy', aliases=['ship'])
    g.add_alias('old', 'deploy', deprecated=True)
    for name in ('ship', 'old'):
        assert g.resolve_command(click.Context(g), [name, 'x'])[0] == 'deploy'
        r = CliRunner().invoke(g, [name, 'x'])
        assert r.exit_code == 0 and r.stdout == 'deploy:deploy:x\n'
        assert g.remove_alias(name) == 'deploy'
        assert g.get_command(click.Context(g), name) is None
        assert name not in g.to_info_dict(click.Context(g)).get('aliases', {})
        assert not g.shell_complete(click.Context(g), name)
        assert name not in CliRunner().invoke(g, ['--help']).output
        with pytest.raises(KeyError):
            g.remove_alias(name)
    with pytest.raises(KeyError):
        g.remove_alias('deploy')
    assert CliRunner().invoke(g, ['deploy', 'x']).stderr == ''
