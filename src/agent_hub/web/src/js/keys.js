// F1: every keyboard shortcut of the web interface.
import { h, dialog } from './ui.js';

export const SHORTCUTS = [
  ['Ctrl+N', 'New chat'], ['Ctrl+Shift+N', 'New brainstorming'], ['Ctrl+K', 'Search chats'],
  ['Alt+Up / Alt+Down', 'Previous / next chat'], ['Ctrl+1 … 7', 'Chats · Calendar · To-do · E-mail · Purrview · Notes · Code'], ['Ctrl+,', 'Settings'],
  ['Ctrl+8 · Ctrl+9', 'Presentations · Posters'],
  ['Ctrl+B', 'Show / hide the sidebar'], ['Enter', 'Send (Shift+Enter: new line)'], ['Up (empty message)', 'Edit the last message'],
  ['Esc', 'Stop the reply'], ['Alt+Y / Alt+N / Alt+A', 'Allow / deny / always allow the approval card'],
  ['Hold F11 or Ctrl+Space', 'Voice input'], ['Calendar: d w m a', 'Day · week · month · schedule'],
  ['Calendar: t j k c', 'Today · next · previous · new event'], ['To-do: n', 'New task'],
  ['Ctrl+Shift+M', 'Choose the model of this chat'], ['@claude · @codex · @local', 'In a message: send it to that AI (Tab completes)'], ['@reviewer · @searcher …', 'In a message: ask that agent for this message'],
  ['Ctrl+Shift+F', 'Full access on / off (on the Code page: search in the folder)'],
  ['Code: F5 · Ctrl+S · Ctrl+P', 'Run the open file · save · go to a file'],
  ['Code: Ctrl+/ · Tab · Shift+Tab', 'Comment lines · indent · outdent'],
  ['Code: Ctrl+F · Ctrl+H · Ctrl+G', 'Find · replace · go to a line'],
  ['Code: Alt+Up / Alt+Down · Ctrl+`', 'Move lines · show / hide the output'], ['More menu', 'Help, chat actions, detach / dock'], ['F1', 'This list'],
];

export function shortcutsHelp() {
  dialog('Keyboard shortcuts', h('div', {}, SHORTCUTS.map(([k, t]) => h('div', { class: 'list-row' },
    h('div', { class: 'grow' }, t), h('kbd', {}, k)))), [{ label: 'Close' }]);
}
