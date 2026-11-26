// Offline only: evaluate the actual rule with a minimal polkit API stub.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');

const source = fs.readFileSync(path.join(__dirname, '50-jarvis-recovery.rules'), 'utf8');
const callbacks = [];
const context = vm.createContext({
    polkit: { Result: { YES: 'yes', NO: 'no' }, addRule: rule => callbacks.push(rule) },
});
vm.runInContext(source, context, { timeout: 1000 });
assert.equal(callbacks.length, 1);
const unit = 'jarvis-recovery-demo.service';
const actionId = 'org.freedesktop.systemd1.manage-units';

function decision(verb, ...args) {
    const requestedUnit = args.length > 0 ? args[0] : unit;
    const user = args.length > 1 ? args[1] : 'jarvis';
    const id = args.length > 2 ? args[2] : actionId;
    const details = { unit: requestedUnit, verb };
    const actual = callbacks[0]({ id, lookup: key => details[key] }, { user });
    assert.equal(actual, context.jarvisRecoveryDecision(user, id, requestedUnit, verb));
    return actual;
}

test('runbook embedded rule and standalone rule are character-identical (LF normalized)', () => {
    const runbook = fs.readFileSync(path.resolve(__dirname, '../../../../02-DOCUMENTATION/03-governance/HARDWARE_RUNBOOK.md'), 'utf8')
        .replace(/\r\n/g, '\n');
    const match = runbook.match(/<!-- F046-POLKIT-BEGIN -->\n```javascript\n([\s\S]*?)```\n<!-- F046-POLKIT-END -->/);
    assert.ok(match, 'missing uniquely marked rule block');
    assert.equal(runbook.split('<!-- F046-POLKIT-BEGIN -->').length, 2);
    assert.equal(match[1], source.replace(/\r\n/g, '\n'));
});

for (const verb of ['start', 'stop', 'restart', 'is-active']) {
    test(`authorized canonical unit + ${verb} -> YES`, () => {
        assert.equal(decision(verb), 'yes');
    });
}

test('unauthorized units and wildcard-like inputs -> NO for every allowed verb', () => {
    for (const other of ['some-other-service.service', 'jarvis-recovery-demo',
        'jarvis-recovery-demo.service.extra', 'jarvis-recovery-demo@x.service',
        '*.service', 'jarvis-recovery-demo*', 'jarvis-recovery-demo.service other.service',
        '/jarvis-recovery-demo.service', 'JARVIS-recovery-demo.service', '', null, undefined]) {
        for (const verb of ['start', 'stop', 'restart', 'is-active']) {
            assert.equal(decision(verb, other), 'no');
        }
    }
});

test('authorized unit + unauthorized or missing verb -> NO', () => {
    for (const verb of ['kill', 'reload', 'set-property', 'enable', 'reset-failed',
        'try-restart', 'restart extra', '*', 'START', '', null, undefined]) {
        assert.equal(decision(verb), 'no');
    }
});

test('other identities or polkit actions are not granted or decided by this rule', () => {
    for (const user of ['root', 'Jarvis', 'jarvis-other', '', null, undefined]) {
        assert.equal(decision('restart', unit, user), undefined);
    }
    for (const id of ['org.freedesktop.systemd1.manage-unit-files',
        'org.freedesktop.systemd1.reload-daemon', '', null, undefined]) {
        assert.equal(callbacks[0]({ id, lookup: key => ({ unit, verb: 'restart' })[key] },
            { user: 'jarvis' }), undefined);
    }
});
