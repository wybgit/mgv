/* DSH 0.2.2-rc.5 lazy client bundle. No runtime transpiler or remote assets. */
window.__ModuleLoader__.load({id: '@mgv/dsh-model-harness', factory: require => {
  const React = require('react');
  function Workbench() {
    return React.createElement('iframe', {title: '模型泛化验证工作台', src: '/mgv/workbench/',
      style: {width: '100%', height: '100%', border: 0, display: 'block'},
      allow: '', referrerPolicy: 'same-origin'});
  }
  function Icon({size = 20}) {
    return React.createElement('span', {style: {fontSize: size}, 'aria-hidden': true}, '◇');
  }
  return {inject: ['slots', 'layout'], apply(ctx) {
    ctx.slots.inject('main', () => ctx.slots.register({name: 'main', key: 'mgv-workbench'}, Workbench));
    ctx.slots.inject('sidebar.panellist', () => ctx.slots.register({
      name: 'sidebar.panellist', id: 'mgv-workbench', order: 30, label: () => '模型泛化验证',
    }, Icon));
  }};
}});
