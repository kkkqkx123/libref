import { mount } from '@vue/test-utils';
import { ElSelect } from 'element-plus';
import { describe, expect, it } from 'vitest';
import EcosystemSelect from './EcosystemSelect.vue';

describe('EcosystemSelect', () => {
  it('is a filterable, clearable closed-set select', async () => {
    const wrapper = mount(EcosystemSelect, {
      props: { modelValue: 'pypi', options: ['npm', 'pypi'] },
    });
    const select = wrapper.findComponent(ElSelect);
    expect(select.props('filterable')).toBe(true);
    expect(select.props('clearable')).toBe(true);
    // Not allow-create: typing narrows the options, values stay enumerated.
    expect(select.props('allowCreate')).toBeFalsy();
    await wrapper.unmount();
  });
});
