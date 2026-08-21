from django import forms
from .models import Product
from django import forms
from .models import Product


class ProductForm(forms.ModelForm):

    class Meta:
        model = Product

        fields = [
            'name',
            'brand',
            'price',
            'discount',
            'shipping_fees',
            'stock',
            'category',
            'short_description',
            'detailed_description',
            'specifications',
            'discount_duration_hours',
            'image',

            # SEO
            'focus_keyword',
            'seo_title',
            'meta_description',
        ]

        widgets = {
            'short_description': forms.Textarea(
                attrs={
                    'rows': 3,
                    'maxlength': 300,
                }
            ),

            'detailed_description': forms.Textarea(
                attrs={
                    'rows': 12,
                }
            ),

            'specifications': forms.Textarea(
                attrs={
                    'rows': 8,
                }
            ),

            'seo_title': forms.TextInput(
                attrs={
                    'maxlength': 255,
                }
            ),

            'meta_description': forms.Textarea(
                attrs={
                    'rows': 4,
                    'maxlength': 320,
                }
            ),
        }

from django import forms
from django.contrib.auth.models import User


class SignupForm(forms.ModelForm):
    password1 = forms.CharField(widget=forms.PasswordInput(attrs={
        "placeholder": "Enter password"
    }))
    password2 = forms.CharField(widget=forms.PasswordInput(attrs={
        "placeholder": "Confirm password"
    }))

    class Meta:
        model = User
        fields = ["email"]

        widgets = {
            "email": forms.EmailInput(attrs={
                "placeholder": "Enter your email"
            })
        }

    def clean_email(self):
        email = self.cleaned_data.get("email").lower()
        if User.objects.filter(email=email).exists():
            raise forms.ValidationError("This email is already registered.")
        return email

    def clean(self):
        cleaned_data = super().clean()
        p1 = cleaned_data.get("password1")
        p2 = cleaned_data.get("password2")

        if p1 and p2 and p1 != p2:
            raise forms.ValidationError("Passwords do not match.")

        return cleaned_data
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.auth import get_user_model

class AllUserPasswordResetForm(PasswordResetForm):
    def get_users(self, email):
        """
        By default, Django filters for 'is_active' AND 'has_usable_password'.
        This override removes the 'has_usable_password' requirement.
        """
        active_users = get_user_model()._default_manager.filter(
            email__iexact=email, is_active=True
        )
        return active_users


from django import forms

from .models import (
    BlogPost,
    BlogCategory
)


class BlogPostForm(forms.ModelForm):

    class Meta:
        model = BlogPost

        fields = [
            "title",
            "category",
            "excerpt",
            "content",
            "featured_image",
            "featured_image_alt",
            "featured_image_caption",
            "focus_keyword",
            "secondary_keywords",
            "search_intent",
            "seo_title",
            "meta_description",
            "canonical_url",
            "og_title",
            "og_description",
            "twitter_title",
            "twitter_description",
            "status",
            "scheduled_at",
        ]

        widgets = {

            "title": forms.TextInput(
                attrs={
                    "class": "form-control"
                }
            ),

            "excerpt": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 3
                }
            ),

            "content": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 20
                }
            ),

            "focus_keyword": forms.TextInput(
                attrs={
                    "class": "form-control"
                }
            ),

            "seo_title": forms.TextInput(
                attrs={
                    "class": "form-control"
                }
            ),

            "meta_description": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 3
                }
            ),

            "canonical_url": forms.URLInput(
                attrs={
                    "class": "form-control"
                }
            ),

            "og_title": forms.TextInput(
                attrs={
                    "class": "form-control"
                }
            ),

            "og_description": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 3
                }
            ),

            "twitter_title": forms.TextInput(
                attrs={
                    "class": "form-control"
                }
            ),

            "twitter_description": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 3
                }
            ),

            "status": forms.Select(
                attrs={
                    "class": "form-select"
                }
            ),

            "scheduled_at": forms.DateTimeInput(
                attrs={
                    "class": "form-control",
                    "type": "datetime-local"
                }
            ),
        }
