<template>
  <el-dialog v-model="visible" :title="messages.admin.attachTitle(principalName)" width="var(--dialog-sm)">
    <el-form :model="form" label-width="var(--form-label-md)">
      <el-form-item :label="messages.admin.keyScopes">
        <TagInput v-model="form.scopes" :placeholder="messages.admin.keyScopesHint" />
      </el-form-item>
      <el-form-item :label="messages.admin.expires">
        <el-date-picker
          v-model="expiresDate"
          type="datetime"
          :placeholder="messages.admin.expiresPlaceholder"
          class="libref-w-full"
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="visible = false">{{ messages.common.cancel }}</el-button>
      <el-button type="primary" :loading="busy" @click="submit">{{ messages.common.issue }}</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { ElButton, ElDatePicker, ElDialog, ElForm, ElFormItem } from 'element-plus';
import { reactive, ref } from 'vue';
import { api } from '../../api/client';
import { messages } from '../../i18n';
import { notifyError, notifySuccess } from '../../stores/notify';
import TagInput from '../common/TagInput.vue';

const visible = defineModel<boolean>({ default: false });
const props = defineProps<{ principalId: number; principalName: string }>();
const emit = defineEmits<{ created: [key: string] }>();

const form = reactive({ scopes: [] as string[] });
const expiresDate = ref<Date | null>(null);
const busy = ref(false);

async function submit(): Promise<void> {
  busy.value = true;
  try {
    const { data } = await api('/admin/principals/{principal_id}/keys', {
      method: 'POST',
      pathParams: { principal_id: props.principalId },
      body: {
        scopes: form.scopes,
        expires_at: expiresDate.value ? expiresDate.value.toISOString() : null,
      },
    });
    notifySuccess(messages.value.admin.keyIssued);
    emit('created', data.key);
    visible.value = false;
    form.scopes = [];
    expiresDate.value = null;
  } catch (err) {
    notifyError(err, messages.value.admin.issueFailed);
  } finally {
    busy.value = false;
  }
}
</script>
