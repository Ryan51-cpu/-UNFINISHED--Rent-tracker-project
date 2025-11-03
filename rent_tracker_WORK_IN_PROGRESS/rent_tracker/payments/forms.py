from django import forms
from .models import OrganizationInvite

class OrganizationInviteForm(forms.ModelForm):
    class Meta:
        model = OrganizationInvite
        fields = ['email']
        widgets = {
            'email': forms.EmailInput(attrs={'placeholder': 'Enter email to invite'})
        }
