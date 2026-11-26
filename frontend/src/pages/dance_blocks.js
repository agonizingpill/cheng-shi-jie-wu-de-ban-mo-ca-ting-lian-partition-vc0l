        import {request} from '../api.js';
        import {actionForm} from '../controls.js';
        import {el, display} from '../dom.js';
        import {status, titleBlock} from '../widgets.js';

        const page = {
  "title": "分区调课与开课登记",
  "module": "课程与调区回执",
  "caption": "课程与调区回执",
  "detail": "原分区停练后可改派同舞室其他区块，并校验可用时段与容量。开课前再次防止进入围挡。同班次受挡的课可合并推算改派方案，确认后一次性切换分区。",
  "path": "/dance_blocks",
  "columns": [
    {
      "name": "code",
      "label": "编号"
    },
    {
      "name": "course",
      "label": "课目"
    },
    {
      "name": "shift",
      "label": "开课时段"
    },
    {
      "name": "headcount",
      "label": "参与人数"
    },
    {
      "name": "home_panel",
      "label": "原分区"
    },
    {
      "name": "live_panel",
      "label": "当前分区"
    },
    {
      "name": "move_note",
      "label": "调区原因"
    },
    {
      "name": "state",
      "label": "课程状态"
    }
  ],
  "layout": "stack",
  "view": "table",
  "actions": [
    {
      "name": "move_class",
      "label": "改派停练区课程",
      "path": "/dance_blocks/move-class",
      "fields": [
        {
          "name": "course",
          "label": "课程号",
          "kind": "text",
          "initial": "CLASS-POP"
        },
        {
          "name": "to_panel",
          "label": "改派分区",
          "kind": "text",
          "initial": "ZONE-B"
        },
        {
          "name": "reason",
          "label": "调区回执备注",
          "kind": "text",
          "initial": "A 区围挡，改窗侧蓝胶带"
        }
      ],
      "help": "保留原课程分区，改派后写入新分区及回执备注。",
      "roles": [
        "operator",
        "reviewer"
      ],
      "success": "已写入"
    },
    {
      "name": "open_class",
      "label": "确认当前区开课",
      "path": "/dance_blocks/open-class",
      "fields": [
        {
          "name": "course",
          "label": "课程号",
          "kind": "text",
          "initial": "CLASS-POP"
        }
      ],
      "help": "围挡撤销或改派后可以确认。",
      "roles": [
        "operator",
        "reviewer"
      ],
      "success": "已写入"
    }
  ]
};

        export const {title} = page;
        export const key = "dance_blocks";

        const moveColumns = [
          {name: "code", label: "课程号"},
          {name: "course", label: "课目"},
          {name: "from_panel", label: "原分区"},
          {name: "to_panel", label: "改派分区"},
          {name: "headcount", label: "人数"},
          {name: "feel_before", label: "换区前脚感"},
          {name: "feel_after", label: "换区后脚感"},
          {name: "feel_delta", label: "脚感差"}
        ];

        function table(rows, columns) {
          if (!rows.length) return status('无。');
          return el('div', {class: 'scroll'}, el('table', {},
            el('thead', {}, el('tr', {}, columns.map(x => el('th', {scope: 'col'}, x.label)))),
            el('tbody', {}, rows.map(row => el('tr', {},
              columns.map(x => el('td', {}, display(row[x.name]))))))));
        }

        function planPanel(refresh) {
          const notice = status('');
          const shift = el('input', {name: 'shift', required: '', value: 'EV-02'});
          const planButton = el('button', {type: 'submit'}, '推算同班次改派方案');
          const confirm = el('button', {type: 'button', disabled: ''}, '核对通过，一次性切换分区');
          const result = el('div', {class: 'plan-result'});
          let current = null;

          const show = (plan) => {
            current = plan;
            const parts = [
              status('保住 ' + plan.saved + ' 节课 · 脚感差合计 ' + plan.feel_cost +
                (plan.message ? ' · ' + plan.message : ''), plan.moves.length ? 'ok' : ''),
              table(plan.moves, moveColumns)
            ];
            if (plan.unplaced.length) {
              parts.push(el('h4', {}, '未能改派'),
                table(plan.unplaced,
                  [{name: 'code', label: '课程号'}, {name: 'course', label: '课目'},
                   {name: 'reason', label: '原因'}]));
            }
            result.replaceChildren(...parts);
            confirm.disabled = !plan.moves.length;
          };

          const recompute = async () => {
            const plan = await request('/dance_blocks/plan-moves', {shift: shift.value.trim()});
            show(plan);
            return plan;
          };

          confirm.addEventListener('click', async () => {
            if (!current) return;
            confirm.disabled = true;
            notice.className = 'status';
            try {
              const data = await request('/dance_blocks/apply-moves',
                {shift: current.shift, token: current.token});
              notice.textContent = '已切换 ' + data.moved.length + ' 节课 · 预排凭证 ' + display(data.token);
              notice.classList.add('ok');
              current = null;
              result.replaceChildren();
              await refresh();
            } catch (error) {
              // 底账有变：旧凭证作废，立即退回重算，重新给出方案待核对。
              current = null;
              result.replaceChildren();
              try {
                await recompute();
                notice.textContent = error.message + '（已退回重算，请重新核对方案）';
                notice.classList.add('error');
              } catch (again) {
                confirm.disabled = true;
                notice.textContent = again.message;
                notice.classList.add('error');
              }
            }
          });
          const form = el('form', {class: 'action', id: 'plan_moves'},
            el('h3', {}, '同班次围挡合并改派'),
            el('p', {}, '只读预排，不占位。按同舞室整班改派，已开课不挪，余位扣除当班已排人数；脚感取最近签认最大密度组的滑步读数中位数。'),
            el('div', {class: 'fields'}, el('label', {}, el('span', {}, '开课时段'), shift)),
            planButton, notice, result, confirm);
          form.addEventListener('submit', async event => {
            event.preventDefault();
            planButton.disabled = true;
            notice.className = 'status';
            try {
              const plan = await recompute();
              notice.textContent = plan.moves.length
                ? '预排凭证 ' + plan.token + '，核对无误后确认。' : '';
            } catch (error) {
              current = null;
              notice.textContent = error.message;
              notice.classList.add('error');
            } finally { planButton.disabled = false; }
          });
          return form;
        }

        export async function render(root, role) {
          const ledger = el('section', {class: 'ledger', 'aria-label': page.caption});
          const refresh = async () => {
            try {
              const rows = await request(page.path);
              ledger.replaceChildren(el('h2', {}, page.caption),
                table(rows, page.columns));
            } catch (error) { ledger.replaceChildren(status(error.message, 'error')); }
          };
          const actions = page.actions.filter(x => x.roles.includes(role));
          const extras = actions.map(x => actionForm(x, refresh));
          if (['operator', 'reviewer'].includes(role)) extras.unshift(planPanel(refresh));
          root.replaceChildren(titleBlock(page.module, page.title, page.detail),
            el('div', {class: 'work ' + page.layout}, ledger,
              extras.length ? el('section', {class: 'actions'}, extras) : null));
          await refresh();
        }
